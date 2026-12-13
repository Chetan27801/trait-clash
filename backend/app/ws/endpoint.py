"""The game WebSocket: /ws/{room_id}?user_id=...

Flow: accept -> join -> register -> deliver -> sync timer -> loop(receive -> parse -> act -> deliver -> sync).
Messages are delivered AFTER rooms.act() returns, never inside the room lock, so a
slow client can't stall the room.

Delivery note: two act() calls can finish in order v1, v2 but their deliveries can
interleave, so a client may see v2 before v1. Clients must ignore any view whose
`version` is lower than the last one they rendered.
"""

from typing import Annotated

from fastapi import APIRouter, Path, Query, WebSocket, WebSocketDisconnect
from pydantic import ValidationError
from starlette.websockets import WebSocketState

from app.ws.hub import ConnectionHub
from app.ws.protocol import error_msg, parse_client_msg
from app.ws.rooms import RoomFull, RoomManager
from app.ws.timers import TurnTimers

router = APIRouter()

ID_PATTERN = r"^[A-Za-z0-9_-]{1,64}$"

# Application close codes (4000-4999 are reserved for apps by the WebSocket spec).
CLOSE_ROOM_FULL = 4001
CLOSE_REPLACED = 4002


@router.websocket("/ws/{room_id}")
async def play(
    ws: WebSocket,
    room_id: Annotated[str, Path(pattern=ID_PATTERN)],
    # PLACEHOLDER identity until M5 (JWT): anyone can claim any user_id and take that seat.
    user_id: Annotated[str, Query(pattern=ID_PATTERN)],
) -> None:
    rooms: RoomManager = ws.app.state.rooms
    hub: ConnectionHub = ws.app.state.hub
    timers: TurnTimers = ws.app.state.timers

    await ws.accept()
    try:
        player, outbox = await rooms.join(room_id, user_id)
    except RoomFull:
        await ws.close(code=CLOSE_ROOM_FULL, reason="room is full")
        return

    replaced = hub.register(room_id, player, ws)
    if replaced is not None:
        await _close_quietly(replaced, CLOSE_REPLACED, "replaced by a newer connection")
    await hub.deliver(room_id, outbox)
    timers.sync(room_id)  # the game may have just started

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
            await hub.deliver(room_id, outbox)
            timers.sync(room_id)  # new decision -> new clock
    except WebSocketDisconnect:
        pass
    finally:
        hub.unregister(room_id, player, ws)
        timers.sync(room_id)  # may delete a finished or abandoned room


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
