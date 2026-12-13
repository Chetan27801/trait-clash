"""The game WebSocket: /ws/{room_id}?user_id=...

Flow: accept -> watch room -> join -> register -> deliver -> sync timer
      -> loop(receive -> parse -> act -> deliver -> sync) -> unregister -> unwatch -> sync.

`rooms` and `fanout` are interfaces: in memory on one node (M2), or Redis-backed
across nodes (M3). This file doesn't know which.

Messages are delivered AFTER rooms.act() returns, never inside a lock, so a slow
client can't stall the room.

Delivery note: two act() calls can finish in order v1, v2 but their deliveries can
interleave, so a client may see v2 before v1. Clients must ignore any view whose
`version` is lower than the last one they rendered.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.websockets import WebSocketState

from app.ws.fanout import Fanout
from app.ws.hub import ConnectionHub
from app.ws.protocol import error_msg, parse_client_msg
from app.ws.rooms import NotInRoom, RoomFull, Rooms
from app.ws.timers import TurnTimers

router = APIRouter()

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

# Application close codes (4000-4999 are reserved for apps by the WebSocket spec).
CLOSE_ROOM_FULL = 4001
CLOSE_REPLACED = 4002
CLOSE_EXPIRED = 4003
CLOSE_POLICY = 1008  # standard "policy violation"


@router.websocket("/ws/{room_id}")
async def play(
    ws: WebSocket,
    room_id: Annotated[str, Path(pattern=ID_PATTERN)],
    # PLACEHOLDER identity until M5 (JWT): anyone can claim any user_id and take that seat.
    user_id: Annotated[str, Query(pattern=ID_PATTERN)],
) -> None:
    rooms: Rooms = ws.app.state.rooms
    hub: ConnectionHub = ws.app.state.hub
    fanout: Fanout = ws.app.state.fanout
    timers: TurnTimers = ws.app.state.timers

    # Browsers always send Origin on a WebSocket handshake, and CORS doesn't apply to
    # WebSockets, so check it here: only our own frontend may open game sockets.
    # Closing before accept() rejects the handshake (the browser sees a 403).
    allowed: list[str] = ws.app.state.allowed_origins
    if allowed and ws.headers.get("origin", "").rstrip("/") not in allowed:
        await ws.close(code=CLOSE_POLICY)
        return

    await ws.accept()
    # Subscribe BEFORE joining: with several nodes, the opponent's next move may be
    # published right after our join, and we must already be listening for it.
    await fanout.watch(room_id)
    try:
        player, outbox = await rooms.join(room_id, user_id)
    except RoomFull:
        if not hub.room_connected(room_id):
            await fanout.unwatch(room_id)
        await ws.close(code=CLOSE_ROOM_FULL, reason="room is full")
        return

    replaced = hub.register(room_id, player, ws)
    if replaced is not None:
        await _close_quietly(replaced, CLOSE_REPLACED, "replaced by a newer connection")
    await fanout.deliver(room_id, outbox)
    await timers.sync(room_id)  # the game may have just started

    try:
        # Stop if this socket was closed server-side (e.g. replaced by a reconnect).
        while ws.application_state is WebSocketState.CONNECTED:
            raw = await ws.receive_text()
            try:
                msg = parse_client_msg(raw)
            except ValidationError as e:
                # A bad frame is a client bug, not a reason to drop the connection.
                await ws.send_json(error_msg("bad_message", _summarize(e)))
                continue
            outbox = await rooms.act(room_id, user_id, msg)
            await fanout.deliver(room_id, outbox)
            await timers.sync(room_id)  # new decision -> new clock
    except WebSocketDisconnect:
        pass
    except NotInRoom:
        # The room expired (Redis TTL) while this socket was idle.
        await _close_quietly(ws, CLOSE_EXPIRED, "this game has expired")
    finally:
        hub.unregister(room_id, player, ws)
        if not hub.room_connected(room_id):
            await fanout.unwatch(room_id)
        await timers.sync(room_id)  # may release a finished or abandoned room


async def _close_quietly(ws: WebSocket, code: int, reason: str) -> None:
    if ws.application_state is WebSocketState.CONNECTED:
        try:
            await ws.close(code=code, reason=reason)
        except (RuntimeError, OSError):
            pass  # already gone


def _summarize(e: ValidationError) -> str:
    parts = [
        f"{'.'.join(map(str, err['loc'])) or 'message'}: {err['msg']}"
        for err in e.errors()
    ]
    return "; ".join(parts[:3])
