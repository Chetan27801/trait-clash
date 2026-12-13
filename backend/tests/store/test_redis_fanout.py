"""RedisFanout: messages reach sockets on whichever node holds them."""

from collections.abc import AsyncIterator
from typing import Any, cast

import pytest
from fastapi import WebSocket
from redis.asyncio import Redis

from app.store.fanout import RedisFanout
from app.ws.hub import ConnectionHub
from app.ws.rooms import Outbox
from tests.store.conftest import FakeSocket, wait_until

ROOM = "r1"
Nodes = tuple[RedisFanout, ConnectionHub, RedisFanout, ConnectionHub]


def msg(n: int) -> dict[str, Any]:
    return {"type": "state", "n": n}


@pytest.fixture
async def nodes(redis: Redis) -> AsyncIterator[Nodes]:
    hub_a, hub_b = ConnectionHub(), ConnectionHub()
    a, b = RedisFanout(redis, hub_a, "A"), RedisFanout(redis, hub_b, "B")
    await a.start()
    await b.start()
    yield a, hub_a, b, hub_b
    await a.stop()
    await b.stop()


def connect(hub: ConnectionHub, player: int) -> FakeSocket:
    sock = FakeSocket()
    hub.register(ROOM, 0 if player == 0 else 1, cast(WebSocket, sock))
    return sock


async def test_message_reaches_the_other_node(nodes: Nodes) -> None:
    a, hub_a, b, hub_b = nodes
    alice, bob = connect(hub_a, 0), connect(hub_b, 1)
    await a.watch(ROOM)
    await b.watch(ROOM)

    outbox: Outbox = [(0, msg(1)), (1, msg(1))]
    await a.deliver(ROOM, outbox)

    assert alice.messages == [msg(1)]  # local seat: delivered directly
    await wait_until(lambda: bob.messages == [msg(1)])  # remote seat: via pub/sub


async def test_no_duplicates_when_both_seats_are_local(
    nodes: Nodes, redis: Redis
) -> None:
    a, hub_a, _, _ = nodes
    alice, bob = connect(hub_a, 0), connect(hub_a, 1)
    await a.watch(ROOM)
    async with redis.pubsub() as spy:
        await spy.subscribe("tc:room:" + ROOM)
        await a.deliver(ROOM, [(0, msg(1)), (1, msg(1))])
        await spy.get_message(timeout=0.2)  # subscribe confirmation
        assert await spy.get_message(timeout=0.2) is None  # nothing was published
    assert alice.messages == [msg(1)] and bob.messages == [msg(1)]


async def test_sender_only_messages_stay_local(nodes: Nodes) -> None:
    a, hub_a, b, hub_b = nodes
    alice = connect(hub_a, 0)
    bob_on_b = connect(hub_b, 1)
    await b.watch(ROOM)
    await a.deliver(ROOM, [(0, {"type": "error", "code": "bad_bet"})])
    assert alice.messages == [{"type": "error", "code": "bad_bet"}]
    await a.deliver(ROOM, [(1, msg(2))])  # a later real message still arrives
    await wait_until(lambda: bob_on_b.messages == [msg(2)])


async def test_unwatch_stops_delivery(nodes: Nodes) -> None:
    a, _, b, hub_b = nodes
    bob = connect(hub_b, 1)
    await b.watch(ROOM)
    await a.deliver(ROOM, [(1, msg(1))])
    await wait_until(lambda: len(bob.messages) == 1)

    await b.unwatch(ROOM)
    await a.deliver(ROOM, [(1, msg(2))])
    await a.deliver(ROOM, [(1, msg(3))])
    # give pub/sub a moment; nothing more may arrive
    with pytest.raises(TimeoutError):
        await wait_until(lambda: len(bob.messages) > 1, timeout=0.3)


async def test_order_is_preserved_from_one_node(nodes: Nodes) -> None:
    a, _, b, hub_b = nodes
    bob = connect(hub_b, 1)
    await b.watch(ROOM)
    for n in range(50):
        await a.deliver(ROOM, [(1, msg(n))])
    await wait_until(lambda: len(bob.messages) == 50)
    assert [m["n"] for m in bob.messages] == list(range(50))
