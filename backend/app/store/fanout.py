"""RedisFanout: deliver an Outbox to sockets on ANY node via Redis pub/sub.

deliver(): send to seats connected to this node directly; publish the rest on
`tc:room:{room}`. Every node subscribes to the rooms it holds sockets for and
delivers what it receives to its own seats. Each payload carries the sender's
node id, so a node ignores its own publishes (it already delivered locally).

Messages are full per-player messages (each player's own view), not "version N
changed, go read it". A node that re-read the state could find it had already
moved on, pairing events from version N with a view of N+1. Hidden cards do pass
through Redis, but only between our own nodes; browsers still get only their view.

Pub/sub is at-most-once: a node that is briefly disconnected misses messages. The
client's version guard and rejoin cover this for now; M4 adds replay from Streams.
"""

import asyncio
import json
import logging

from redis.asyncio import Redis
from redis.asyncio.client import PubSub

from app.engine.types import PlayerId
from app.ws.hub import ConnectionHub
from app.ws.rooms import Outbox

log = logging.getLogger(__name__)

PREFIX = "tc:room:"


def channel(room_id: str) -> str:
    return PREFIX + room_id


class RedisFanout:
    def __init__(self, redis: Redis, hub: ConnectionHub, node_id: str) -> None:
        self._redis = redis
        self._hub = hub
        self.node_id = node_id
        self._pubsub: PubSub = redis.pubsub(ignore_subscribe_messages=True)
        self._watched: set[str] = set()
        self._listener: asyncio.Task[None] | None = None

    async def start(self) -> None:
        # A pub/sub connection needs at least one subscription before it can be read,
        # so every node also listens on its own control channel.
        await self._pubsub.subscribe(f"tc:node:{self.node_id}")
        self._listener = asyncio.create_task(self._listen())

    async def stop(self) -> None:
        if self._listener is not None:
            self._listener.cancel()
            try:
                await self._listener
            except asyncio.CancelledError:
                pass
        await self._pubsub.aclose()

    # ---------- Fanout interface ----------
    async def deliver(self, room_id: str, outbox: Outbox) -> None:
        if not outbox:
            return
        # Seats on this node: deliver directly, no Redis round trip.
        await self._hub.deliver(room_id, outbox)
        remote = [(p, m) for p, m in outbox if not self._hub.is_connected(room_id, p)]
        if remote:
            payload = json.dumps({"from": self.node_id, "messages": remote})
            await self._redis.publish(channel(room_id), payload)

    async def watch(self, room_id: str) -> None:
        if room_id not in self._watched:
            self._watched.add(room_id)
            await self._pubsub.subscribe(channel(room_id))

    async def unwatch(self, room_id: str) -> None:
        if room_id in self._watched:
            self._watched.discard(room_id)
            await self._pubsub.unsubscribe(channel(room_id))

    # ---------- receiving ----------
    async def _listen(self) -> None:
        async for message in self._pubsub.listen():
            if message.get("type") != "message":
                continue
            try:
                await self._handle(message["channel"], message["data"])
            except Exception:
                log.exception(
                    "failed to handle pub/sub message on %s", message.get("channel")
                )

    async def _handle(self, chan: str, data: str) -> None:
        if not chan.startswith(PREFIX):
            return  # control channel: nothing to do yet
        payload = json.loads(data)
        if payload["from"] == self.node_id:
            return  # our own publish; we delivered locally already
        room_id = chan.removeprefix(PREFIX)
        outbox: Outbox = [(_seat(p), m) for p, m in payload["messages"]]
        await self._hub.deliver(room_id, outbox)  # the hub skips seats not on this node


def _seat(raw: int) -> PlayerId:
    return 0 if raw == 0 else 1
