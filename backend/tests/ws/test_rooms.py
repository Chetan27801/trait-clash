import asyncio
from typing import Any

import pytest

from app.engine.types import Phase, PlayerId
from app.ws.protocol import AttackMsg, CallMsg, ClientMsg, FoldMsg, RaiseMsg
from app.ws.rooms import NotInRoom, Outbox, RoomFull, RoomManager
from tests.engine.conftest import make_cards

ROOM = "room-1"


@pytest.fixture
def rooms() -> RoomManager:
    return RoomManager(make_cards(20), seed_source=lambda: 7)


async def started(rooms: RoomManager) -> RoomManager:
    await rooms.join(ROOM, "alice")
    await rooms.join(ROOM, "bob")
    return rooms


def to(outbox: Outbox, player: PlayerId) -> list[dict[str, Any]]:
    return [msg for p, msg in outbox if p == player]


def first_attack(rooms: RoomManager) -> AttackMsg:
    room = rooms.get(ROOM)
    assert room is not None and room.state is not None
    card = room.state.players[0].hand[0]
    return AttackMsg(type="attack", card_id=card.id, trait="a", bet=10)


# ---------- joining ----------
async def test_first_player_waits(rooms: RoomManager) -> None:
    player, outbox = await rooms.join(ROOM, "alice")
    assert player == 0
    assert outbox == [(0, {"type": "waiting"})]


async def test_second_player_starts_game_with_own_views(rooms: RoomManager) -> None:
    await rooms.join(ROOM, "alice")
    player, outbox = await rooms.join(ROOM, "bob")
    assert player == 1
    assert [m["view"]["you"] for m in to(outbox, 0)] == [0]
    assert [m["view"]["you"] for m in to(outbox, 1)] == [1]
    assert to(outbox, 0)[0]["view"]["allowed"] == ("attack",)


async def test_third_player_rejected(rooms: RoomManager) -> None:
    await started(rooms)
    with pytest.raises(RoomFull):
        await rooms.join(ROOM, "carol")


async def test_rejoin_keeps_seat_and_resends_view(rooms: RoomManager) -> None:
    await started(rooms)
    player, outbox = await rooms.join(ROOM, "bob")
    assert player == 1
    assert outbox == [(1, outbox[0][1])] and outbox[0][1]["type"] == "state"


async def test_rejoin_before_start_still_waits(rooms: RoomManager) -> None:
    await rooms.join(ROOM, "alice")
    assert await rooms.join(ROOM, "alice") == (0, [(0, {"type": "waiting"})])


async def test_same_seed_same_game(rooms: RoomManager) -> None:
    other = RoomManager(make_cards(20), seed_source=lambda: 7)
    await started(rooms)
    await started(other)
    a, b = rooms.get(ROOM), other.get(ROOM)
    assert a is not None and b is not None and a.state == b.state


# ---------- acting ----------
async def test_act_before_start_is_an_error(rooms: RoomManager) -> None:
    await rooms.join(ROOM, "alice")
    outbox = await rooms.act(ROOM, "alice", CallMsg(type="call"))
    assert outbox == [
        (
            0,
            {
                "type": "error",
                "code": "not_started",
                "message": "waiting for an opponent",
            },
        )
    ]


async def test_unknown_user_or_room(rooms: RoomManager) -> None:
    await started(rooms)
    with pytest.raises(NotInRoom):
        await rooms.act(ROOM, "mallory", CallMsg(type="call"))
    with pytest.raises(NotInRoom):
        await rooms.act("no-such-room", "alice", CallMsg(type="call"))


async def test_illegal_action_errors_only_the_sender(rooms: RoomManager) -> None:
    await started(rooms)
    outbox = await rooms.act(ROOM, "bob", CallMsg(type="call"))  # not bob's turn
    assert to(outbox, 0) == []
    assert to(outbox, 1)[0]["code"] == "wrong_phase"


async def test_legal_action_broadcasts_own_views_and_public_events(
    rooms: RoomManager,
) -> None:
    await started(rooms)
    attack = first_attack(rooms)
    outbox = await rooms.act(ROOM, "alice", attack)

    alice, bob = to(outbox, 0)[0], to(outbox, 1)[0]
    assert (
        alice["events"]
        == bob["events"]
        == [{"type": "attack_declared", "trait": "a", "bet": 10}]
    )
    assert alice["view"]["pending"]["card"]["id"] == attack.card_id
    assert bob["view"]["pending"]["card"] is None  # defender can't see it
    assert bob["view"]["allowed"] == ("call", "raise", "fold")


async def test_seat_comes_from_the_server_not_the_message(rooms: RoomManager) -> None:
    """Bob sending alice's attack still acts as player 1, so it is rejected."""
    await started(rooms)
    outbox = await rooms.act(ROOM, "bob", first_attack(rooms))
    assert to(outbox, 1)[0]["code"] == "not_your_turn"


# ---------- a whole game, driven only by what each client sees ----------
def choose(view: dict[str, Any]) -> ClientMsg:
    """A bot that only reads its own view, like a real client would."""
    allowed = view["allowed"]
    if "attack" in allowed:
        card = max(view["hand"], key=lambda c: max(c["traits"].values()))
        trait = max(card["traits"], key=card["traits"].get)
        return AttackMsg(
            type="attack", card_id=card["id"], trait=trait, bet=view["bet_range"][0]
        )
    if "raise" in allowed and view["round"] % 3 == 0:
        return RaiseMsg(type="raise")
    if view["round"] % 5 == 0:
        return FoldMsg(type="fold")
    return CallMsg(type="call")


async def test_full_game_through_the_room(rooms: RoomManager) -> None:
    await rooms.join(ROOM, "alice")
    _, outbox = await rooms.join(ROOM, "bob")
    users = {0: "alice", 1: "bob"}
    latest = {p: msg["view"] for p, msg in outbox}

    for _ in range(200):
        if latest[0]["phase"] == Phase.GAME_OVER:
            break
        mover: PlayerId = 0 if latest[0]["your_turn"] else 1
        outbox = await rooms.act(ROOM, users[mover], choose(latest[mover]))
        assert all(msg["type"] == "state" for _, msg in outbox), outbox
        latest = {p: msg["view"] for p, msg in outbox}

    assert latest[0]["phase"] == latest[1]["phase"] == Phase.GAME_OVER
    assert latest[0]["winner"] == latest[1]["winner"]


# ---------- concurrency ----------
async def test_concurrent_actions_apply_exactly_once(rooms: RoomManager) -> None:
    """20 simultaneous copies of the same attack: exactly one wins, the rest are rejected."""
    await started(rooms)
    attack = first_attack(rooms)
    results = await asyncio.gather(
        *(rooms.act(ROOM, "alice", attack) for _ in range(20))
    )

    successes = [r for r in results if r[0][1]["type"] == "state"]
    errors = [r[0][1]["code"] for r in results if r[0][1]["type"] == "error"]
    assert len(successes) == 1
    assert set(errors) == {"wrong_phase"} and len(errors) == 19
    room = rooms.get(ROOM)
    assert room is not None and room.state is not None and room.state.version == 1


async def test_rooms_have_independent_locks(rooms: RoomManager) -> None:
    await rooms.join("a", "u1")
    await rooms.join("b", "u2")
    ra, rb = rooms.get("a"), rooms.get("b")
    assert ra is not None and rb is not None and ra.lock is not rb.lock
