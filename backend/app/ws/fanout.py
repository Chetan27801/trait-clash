"""Fanout: getting an Outbox to the right sockets, wherever they are connected.

LocalFanout (one node, M2): every socket is on this node, so deliver locally.
RedisFanout (app/store/fanout.py, M3): deliver to local seats directly and publish
the rest on Redis so the node holding the other player's socket can deliver it.
"""

from typing import Protocol

from app.ws.hub import ConnectionHub
from app.ws.rooms import Outbox


class Fanout(Protocol):
    async def deliver(self, room_id: str, outbox: Outbox) -> None: ...
    async def watch(self, room_id: str) -> None:
        """This node now has a socket in the room: start receiving its messages."""
        ...

    async def unwatch(self, room_id: str) -> None:
        """This node has no sockets left in the room."""
        ...


class LocalFanout:
    def __init__(self, hub: ConnectionHub) -> None:
        self._hub = hub

    async def deliver(self, room_id: str, outbox: Outbox) -> None:
        await self._hub.deliver(room_id, outbox)

    async def watch(self, room_id: str) -> None:
        pass

    async def unwatch(self, room_id: str) -> None:
        pass
