"""Deadlines, server-side timeouts, and timer scheduling.

RoomManager tests use a fake clock (no waiting). TurnTimers tests use a real
event loop with tiny turn lengths, so they take a fraction of a second.
"""

import asyncio
import time
from collections.abc import Callable

import pytest

from app.engine.types import Phase
from app.ws.hub import ConnectionHub
from app.ws.protocol import AttackMsg
from app.ws.rooms import Room, RoomManager
from app.ws.timers import TurnTimers
from tests.engine.conftest import make_cards

ROOM = "r1"


class FakeClock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def make_rooms(
    turn_seconds: float = 20.0, clock: FakeClock | None = None
) -> RoomManager:
    return RoomManager(
        make_cards(20),
        seed_source=lambda: 7,
        turn_seconds=turn_seconds,
        clock=clock or time.time,
    )


async def start(rooms: RoomManager) -> Room:
    await rooms.join(ROOM, "alice")
    await rooms.join(ROOM, "bob")
    room = rooms.get(ROOM)
    assert room is not None and room.state is not None
    return room


def attack_for(room: Room) -> AttackMsg:
    assert room.state is not None
    card = room.state.players[room.state.attacker].hand[0]
    return AttackMsg(type="attack", card_id=card.id, trait="a", bet=10)


# ---------- deadlines (fake clock) ----------
async def test_deadline_set_when_game_starts() -> None:
    clock = FakeClock()
    rooms = make_rooms(clock=clock)
    await rooms.join(ROOM, "alice")
    _, outbox = await rooms.join(ROOM, "bob")
    assert {msg["deadline"] for _, msg in outbox} == {1020.0}


async def test_each_move_restarts_the_clock() -> None:
    clock = FakeClock()
    rooms = make_rooms(clock=clock)
    room = await start(rooms)
    clock.now = 1005.0
    outbox = await rooms.act(ROOM, "alice", attack_for(room))
    assert outbox[0][1]["deadline"] == 1025.0


async def test_illegal_move_does_not_restart_the_clock() -> None:
    clock = FakeClock()
    rooms = make_rooms(clock=clock)
    room = await start(rooms)
    clock.now = 1005.0
    await rooms.act(ROOM, "bob", attack_for(room))  # not bob's turn
    assert room.deadline == 1020.0


async def test_rejoin_does_not_reset_the_clock() -> None:
    clock = FakeClock()
    rooms = make_rooms(clock=clock)
    await start(rooms)
    clock.now = 1015.0
    _, outbox = await rooms.join(ROOM, "bob")
    assert outbox[0][1]["deadline"] == 1020.0  # still the original deadline


# ---------- RoomManager.timeout ----------
async def test_timeout_applies_for_whoever_is_to_move() -> None:
    rooms = make_rooms()
    room = await start(rooms)
    outbox = await rooms.timeout(ROOM, expected_version=0)
    assert room.state is not None and room.state.version == 1
    # Attack-phase timeout (R7): attacker p0 pays 2 CE, round passes to p1.
    events = outbox[0][1]["events"]
    assert events[0] == {"type": "folded", "player": 0, "ce_lost": 2}
    assert room.state.attacker == 1


async def test_stale_timeout_is_ignored() -> None:
    rooms = make_rooms()
    room = await start(rooms)
    await rooms.act(ROOM, "alice", attack_for(room))  # version 0 -> 1
    assert await rooms.timeout(ROOM, expected_version=0) == []
    assert room.state is not None and room.state.version == 1


async def test_timeout_for_unknown_or_unstarted_room_is_ignored() -> None:
    rooms = make_rooms()
    assert await rooms.timeout("nope", 0) == []
    await rooms.join(ROOM, "alice")
    assert await rooms.timeout(ROOM, 0) == []


# ---------- TurnTimers (real loop, tiny turns) ----------
async def wait_for(condition: Callable[[], bool], timeout: float = 2.0) -> None:
    async def poll() -> None:
        while not condition():
            await asyncio.sleep(0.005)

    await asyncio.wait_for(poll(), timeout)


async def test_timer_fires_after_the_deadline() -> None:
    rooms = make_rooms(turn_seconds=0.05)
    timers = TurnTimers(rooms, ConnectionHub())
    room = await start(rooms)
    await timers.sync(ROOM)

    await asyncio.sleep(0.02)
    assert room.state is not None and room.state.version == 0  # not yet
    await wait_for(lambda: room.state is not None and room.state.version >= 1)
    timers.cancel_all()


async def test_a_move_beats_the_old_timer() -> None:
    rooms = make_rooms(turn_seconds=0.1)
    timers = TurnTimers(rooms, ConnectionHub())
    room = await start(rooms)
    await timers.sync(ROOM)

    await asyncio.sleep(0.06)
    await rooms.act(ROOM, "alice", attack_for(room))  # version 1, new 0.1 s clock
    await timers.sync(ROOM)
    await asyncio.sleep(0.07)  # past the OLD deadline, before the new one
    assert room.state is not None and room.state.version == 1
    timers.cancel_all()


async def test_sync_keeps_the_timer_for_an_unchanged_version() -> None:
    rooms = make_rooms(turn_seconds=10)
    timers = TurnTimers(rooms, ConnectionHub())
    await start(rooms)
    await timers.sync(ROOM)
    first = timers.active(ROOM)
    await timers.sync(ROOM)  # e.g. a rejoin
    assert timers.active(ROOM) is first and first is not None and not first.cancelled()
    timers.cancel_all()


async def test_abandoned_game_times_out_to_the_end_and_is_removed() -> None:
    """Nobody moves: every decision times out, the game ends, and the room is deleted."""
    rooms = make_rooms(turn_seconds=0.002)
    timers = TurnTimers(rooms, ConnectionHub())  # nobody connected
    room = await start(rooms)
    await timers.sync(ROOM)

    await wait_for(lambda: rooms.get(ROOM) is None)
    assert room.state is not None and room.state.phase is Phase.GAME_OVER
    assert timers.active(ROOM) is None


async def test_unstarted_room_with_nobody_connected_is_removed() -> None:
    rooms = make_rooms()
    timers = TurnTimers(rooms, ConnectionHub())
    await rooms.join(ROOM, "alice")
    await timers.sync(ROOM)  # e.g. alice disconnected before anyone joined
    assert rooms.get(ROOM) is None


async def test_cancel_all_stops_every_timer() -> None:
    rooms = make_rooms(turn_seconds=10)
    timers = TurnTimers(rooms, ConnectionHub())
    for rid in ("a", "b"):
        await rooms.join(rid, "x")
        await rooms.join(rid, "y")
        await timers.sync(rid)
    tasks = [timers.active("a"), timers.active("b")]
    timers.cancel_all()
    await asyncio.sleep(0)
    assert all(t is not None and t.cancelled() for t in tasks)


@pytest.mark.parametrize("delay", [0.0, -5.0])
async def test_overdue_deadline_fires_immediately(delay: float) -> None:
    clock = FakeClock()
    rooms = make_rooms(turn_seconds=delay, clock=clock)
    timers = TurnTimers(rooms, ConnectionHub())
    room = await start(rooms)
    await timers.sync(ROOM)
    await wait_for(lambda: room.state is not None and room.state.version >= 1)
    timers.cancel_all()
