"""ConnectionHub: which socket belongs to which seat, and delivering outboxes.

Kept separate from RoomManager on purpose: rooms decide WHAT to send, the hub
decides WHERE. In M3 the hub becomes per-node and Redis pub/sub carries
messages between nodes; the room logic doesn't change.
"""

import asyncio

from fastapi import WebSocket, WebSocketDisconnect

from app.engine.types import PlayerId
from app.ws.protocol import ServerMsg
from app.ws.rooms import Outbox

Seat = tuple[str, PlayerId]  # (room_id, player)


class ConnectionHub:
    def __init__(self) -> None:
        self._sockets: dict[Seat, WebSocket] = {}

    def register(
        self, room_id: str, player: PlayerId, ws: WebSocket
    ) -> WebSocket | None:
        """Store `ws` for this seat. Returns the socket it replaced, for the caller to close."""
        old = self._sockets.get((room_id, player))
        self._sockets[(room_id, player)] = ws
        return old if old is not ws else None

    def unregister(self, room_id: str, player: PlayerId, ws: WebSocket) -> None:
        """Remove only if `ws` is still the registered socket.

        A reconnect registers the new socket before the old one's disconnect handler
        runs; a blind delete would remove the NEW connection.
        """
        if self._sockets.get((room_id, player)) is ws:
            del self._sockets[(room_id, player)]

    def is_connected(self, room_id: str, player: PlayerId) -> bool:
        return (room_id, player) in self._sockets

    def room_connected(self, room_id: str) -> bool:
        """Is anyone in this room connected right now?"""
        return any(rid == room_id for rid, _ in self._sockets)

    async def deliver(self, room_id: str, outbox: Outbox) -> None:
        """Send to all recipients concurrently, so one slow client doesn't delay the other."""
        await asyncio.gather(*(self._send(room_id, p, msg) for p, msg in outbox))

    async def _send(self, room_id: str, player: PlayerId, msg: ServerMsg) -> None:
        ws = self._sockets.get((room_id, player))
        if ws is None:
            return  # not connected right now; they get a fresh view when they rejoin
        try:
            await ws.send_json(msg)
        except (WebSocketDisconnect, RuntimeError, OSError):
            # The socket died between lookup and send. Drop it; never let one
            # dead client break delivery to the other player.
            self.unregister(room_id, player, ws)
