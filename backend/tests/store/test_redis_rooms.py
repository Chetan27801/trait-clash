"""RedisRoomManager against a real Redis. "Node A" and "node B" are two managers
sharing one Redis, exactly like two app containers in production."""

import asyncio
from typing import Any

import pytest
from redis.asyncio import Redis

from app.engine.types import Phase, PlayerId
from app.store.codec import decode_state
from app.store.redis_rooms import (
    ACTIVE_TTL,
    FINISHED_TTL,
    RedisRoomManager,
    game_key,
    seats_key,
)
from app.ws.protocol import AttackMsg, CallMsg
from app.ws.rooms import NotInRoom, Outbox, RoomFull
from tests.engine.conftest import make_cards
from tests.ws.bots import choose

ROOM = "r1"


def node(redis: Redis, **kwargs: Any) -> RedisRoomManager:
    return RedisRoomManager(redis, make_cards(20), seed_source=lambda: 7, **kwargs)


def to(outbox: Outbox, player: PlayerId) -> list[dict[str, Any]]:
    return [m for p, m in outbox if p == player]


async def start(a: RedisRoomManager, b: RedisRoomManager) -> Outbox:
    await a.join(ROOM, "alice")
    _, outbox = await b.join(ROOM, "bob")
    return outbox


def first_attack(outbox: Outbox) -> AttackMsg:
    view = to(outbox, 0)[0]["view"]
    return AttackMsg(type="attack", card_id=view["hand"][0]["id"], trait="a", bet=10)


# ---------- joining ----------
async def test_first_waits_then_second_starts_for_both(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    player, outbox = await a.join(ROOM, "alice")
    assert (player, outbox) == (0, [(0, {"type": "waiting"})])

    outbox = await start(a, b)
    assert [m["view"]["you"] for _, m in outbox] == [0, 1]
    assert await redis.hget(game_key(ROOM), "version") == "0"


async def test_third_user_is_rejected(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    await start(a, b)
    with pytest.raises(RoomFull):
        await a.join(ROOM, "carol")


async def test_rejoin_on_another_node_keeps_seat_and_deadline(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    started = await start(a, b)
    deadline = started[0][1]["deadline"]
    player, outbox = await a.join(ROOM, "bob")  # bob reconnects through node A
    assert player == 1
    assert outbox[0][1]["deadline"] == deadline


async def test_concurrent_joins_on_two_nodes_get_different_seats(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    (pa, _), (pb, _) = await asyncio.gather(a.join(ROOM, "alice"), b.join(ROOM, "bob"))
    assert {pa, pb} == {0, 1}
    assert await redis.hgetall(seats_key(ROOM)) in (
        {"alice": "0", "bob": "1"},
        {"alice": "1", "bob": "0"},
    )


async def test_concurrent_game_start_creates_one_game(redis: Redis) -> None:
    """Both seats fill at the same time on two nodes: exactly one CREATE wins."""
    seeds = iter([111, 222])
    a = RedisRoomManager(redis, make_cards(20), seed_source=lambda: next(seeds))
    b = RedisRoomManager(redis, make_cards(20), seed_source=lambda: next(seeds))
    await asyncio.gather(a.join(ROOM, "alice"), b.join(ROOM, "bob"))
    for _ in range(3):  # rejoins see the same single game
        await asyncio.gather(a.join(ROOM, "alice"), b.join(ROOM, "bob"))
    assert await redis.hget(game_key(ROOM), "version") == "0"
    assert await redis.hget(game_key(ROOM), "seed") in ("111", "222")


# ---------- acting ----------
async def test_move_on_one_node_is_seen_by_the_other(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    started = await start(a, b)
    await a.act(ROOM, "alice", first_attack(started))
    outbox = await b.act(
        ROOM, "bob", CallMsg(type="call")
    )  # node B sees alice's attack
    assert all(m["type"] == "state" for _, m in outbox)
    assert to(outbox, 0)[0]["view"]["version"] == 2


async def test_illegal_action_errors_only_the_sender(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    await start(a, b)
    outbox = await b.act(ROOM, "bob", CallMsg(type="call"))
    assert outbox == [
        (
            1,
            {
                "type": "error",
                "code": "wrong_phase",
                "message": "not allowed during await_attack",
            },
        )
    ]


async def test_unknown_user_or_room(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    await start(a, b)
    with pytest.raises(NotInRoom):
        await a.act(ROOM, "mallory", CallMsg(type="call"))
    with pytest.raises(NotInRoom):
        await a.act("nope", "alice", CallMsg(type="call"))


async def test_concurrent_identical_moves_on_two_nodes_apply_once(redis: Redis) -> None:
    """The compare-and-set at work: 20 copies of one attack, split across nodes."""
    a, b = node(redis), node(redis)
    attack = first_attack(await start(a, b))
    results = await asyncio.gather(*(n.act(ROOM, "alice", attack) for n in [a, b] * 10))
    successes = [r for r in results if r[0][1]["type"] == "state"]
    errors = {r[0][1]["code"] for r in results if r[0][1]["type"] == "error"}
    assert len(successes) == 1
    assert errors == {"wrong_phase"}
    assert await redis.hget(game_key(ROOM), "version") == "1"


async def test_full_game_with_players_on_different_nodes(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    outbox = await start(a, b)
    nodes = {0: (a, "alice"), 1: (b, "bob")}
    latest = {p: m["view"] for p, m in outbox}
    for _ in range(200):
        if latest[0]["phase"] == Phase.GAME_OVER:
            break
        mover: PlayerId = 0 if latest[0]["your_turn"] else 1
        manager, user = nodes[mover]
        outbox = await manager.act(ROOM, user, choose(latest[mover]))
        assert all(m["type"] == "state" for _, m in outbox), outbox
        latest = {p: m["view"] for p, m in outbox}
    assert latest[0]["phase"] == Phase.GAME_OVER
    stored = decode_state(await redis.hget(game_key(ROOM), "state") or "")
    assert stored.phase is Phase.GAME_OVER and stored.version == latest[0]["version"]


# ---------- timeouts ----------
async def test_timeout_applies_once(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    await start(a, b)
    first, second = await asyncio.gather(a.timeout(ROOM, 0), b.timeout(ROOM, 0))
    assert sorted([len(first), len(second)]) == [
        0,
        2,
    ]  # one node applied, one was a no-op
    assert await redis.hget(game_key(ROOM), "version") == "1"


async def test_stale_timeout_after_a_move_on_another_node(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    started = await start(a, b)
    await b.act(ROOM, "alice", first_attack(started))  # version 0 -> 1 via node B
    assert await a.timeout(ROOM, expected_version=0) == []
    assert await redis.hget(game_key(ROOM), "version") == "1"


async def test_status_and_release(redis: Redis) -> None:
    a, b = node(redis), node(redis)
    assert await a.status(ROOM) is None
    await start(a, b)
    status = await a.status(ROOM)
    assert status is not None and status.version == 0 and status.running
    await a.release(ROOM)  # a no-op: other nodes may still need the room
    assert await a.status(ROOM) is not None


# ---------- expiry ----------
async def test_keys_expire_and_finished_games_expire_sooner(redis: Redis) -> None:
    a, b = node(redis, turn_seconds=0.0), node(redis)
    await start(a, b)
    assert 0 < await redis.ttl(game_key(ROOM)) <= ACTIVE_TTL
    assert 0 < await redis.ttl(seats_key(ROOM)) <= ACTIVE_TTL
    version = 0
    while (status := await a.status(ROOM)) is not None and status.running:
        await a.timeout(ROOM, version)  # nobody moves: time out to the end
        version += 1
    assert 0 < await redis.ttl(game_key(ROOM)) <= FINISHED_TTL
