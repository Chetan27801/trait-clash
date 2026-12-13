"""End-to-end tests over real WebSocket frames, using FastAPI's TestClient.

The app is built with an injected RoomManager (fake cards), so no Postgres is needed.
`with TestClient(app)` matters: it runs the lifespan and keeps ONE event loop for all
connections, which the per-room asyncio.Lock needs.
"""

from collections.abc import Iterator
from typing import Any

import pytest
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession
from starlette.websockets import WebSocketDisconnect

from app.engine.types import Phase
from app.main import create_app
from app.ws.endpoint import CLOSE_REPLACED, CLOSE_ROOM_FULL
from app.ws.rooms import RoomManager
from tests.engine.conftest import make_cards
from tests.ws.bots import choose


@pytest.fixture
def client() -> Iterator[TestClient]:
    app = create_app(rooms=RoomManager(make_cards(20), seed_source=lambda: 7))
    with TestClient(app) as c:
        yield c


def url(user: str, room: str = "r1") -> str:
    return f"/ws/{room}?user_id={user}"


def start_game(
    a: WebSocketTestSession, b: WebSocketTestSession
) -> dict[int, dict[str, Any]]:
    """Consume the join messages; return each player's first view."""
    assert a.receive_json() == {"type": "waiting"}
    views = {0: a.receive_json()["view"], 1: b.receive_json()["view"]}
    return views


def attack_msg(view: dict[str, Any]) -> dict[str, Any]:
    return {"type": "attack", "card_id": view["hand"][0]["id"], "trait": "a", "bet": 10}


# ---------- joining ----------
def test_first_waits_second_starts(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        views = start_game(a, b)
        assert (views[0]["you"], views[1]["you"]) == (0, 1)
        assert views[0]["allowed"] == ["attack"]  # tuples arrive as JSON arrays


def test_third_user_rejected(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        start_game(a, b)
        with client.websocket_connect(url("carol")) as c:
            with pytest.raises(WebSocketDisconnect) as exc:
                c.receive_json()
            assert exc.value.code == CLOSE_ROOM_FULL


@pytest.mark.parametrize(
    "path", ["/ws/r1", "/ws/r1?user_id=", "/ws/r1?user_id=bad%20id"]
)
def test_missing_or_invalid_user_id_rejected(client: TestClient, path: str) -> None:
    with (
        pytest.raises(WebSocketDisconnect) as exc,
        client.websocket_connect(path) as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 1008  # policy violation: FastAPI's validation failure code


def test_rejoin_replaces_old_socket(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        views = start_game(a, b)
        with client.websocket_connect(url("bob")) as b2:
            assert b2.receive_json()["view"]["you"] == 1  # current state resent
            with pytest.raises(WebSocketDisconnect) as exc:
                b.receive_json()
            assert exc.value.code == CLOSE_REPLACED

            # The new socket is the one that now receives bob's messages.
            a.send_json(attack_msg(views[0]))
            assert a.receive_json()["type"] == "state"
            assert b2.receive_json()["view"]["allowed"] == ["call", "raise", "fold"]


# ---------- acting ----------
def test_illegal_action_only_sender_gets_error(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        views = start_game(a, b)
        b.send_json({"type": "call"})
        assert b.receive_json()["code"] == "wrong_phase"

        # If alice had received the error, it would arrive before this state message.
        a.send_json(attack_msg(views[0]))
        assert a.receive_json()["type"] == "state"


@pytest.mark.parametrize(
    "frame",
    [
        "not json",
        '{"type": "cheat"}',
        '{"type": "call", "player": 0}',
        '{"type": "attack", "card_id": "c00", "trait": "a", "bet": "10"}',
    ],
)
def test_bad_message_keeps_socket_open(client: TestClient, frame: str) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        views = start_game(a, b)
        a.send_text(frame)
        reply = a.receive_json()
        assert (reply["type"], reply["code"]) == ("error", "bad_message")

        a.send_json(attack_msg(views[0]))  # the connection still works
        assert a.receive_json()["type"] == "state"
        assert b.receive_json()["type"] == "state"


def test_rooms_are_isolated(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice", "r1")) as a,
        client.websocket_connect(url("bob", "r1")) as b,
        client.websocket_connect(url("carol", "r2")) as c,
    ):
        views = start_game(a, b)
        assert c.receive_json() == {"type": "waiting"}  # r2 has its own game
        a.send_json(attack_msg(views[0]))
        assert a.receive_json()["type"] == "state"


# ---------- a whole game ----------
def test_full_game_over_websockets(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        sockets = {0: a, 1: b}
        latest = start_game(a, b)

        for _ in range(200):
            if latest[0]["phase"] == Phase.GAME_OVER:
                break
            mover = 0 if latest[0]["your_turn"] else 1
            sockets[mover].send_json(choose(latest[mover]).model_dump())
            msgs = {p: s.receive_json() for p, s in sockets.items()}
            assert all(m["type"] == "state" for m in msgs.values()), msgs
            assert msgs[0]["events"] == msgs[1]["events"]  # events are public
            latest = {p: m["view"] for p, m in msgs.items()}

        assert latest[0]["phase"] == latest[1]["phase"] == Phase.GAME_OVER
        assert latest[0]["winner"] == latest[1]["winner"]


# ---------- timers over sockets ----------
def make_client(turn_seconds: float) -> tuple[TestClient, RoomManager]:
    rooms = RoomManager(
        make_cards(20), seed_source=lambda: 7, turn_seconds=turn_seconds
    )
    return TestClient(create_app(rooms=rooms)), rooms


def test_state_messages_carry_a_deadline(client: TestClient) -> None:
    with (
        client.websocket_connect(url("alice")) as a,
        client.websocket_connect(url("bob")) as b,
    ):
        a.receive_json()  # waiting
        msg = b.receive_json()
        assert isinstance(msg["deadline"], float)


def test_idle_player_is_timed_out_and_both_are_told() -> None:
    tc, _ = make_client(turn_seconds=0.1)
    with tc as client, client.websocket_connect(url("alice")) as a:
        with client.websocket_connect(url("bob")) as b:
            start_game(a, b)
            # Nobody moves. The server times out alice's attack (R7).
            msg_a, msg_b = a.receive_json(), b.receive_json()
            assert msg_a["events"] == msg_b["events"]
            assert msg_a["events"][0] == {"type": "folded", "player": 0, "ce_lost": 2}
            assert msg_b["view"]["allowed"] == ["attack"]  # bob attacks next


def test_finished_room_is_removed_when_everyone_leaves() -> None:
    tc, rooms = make_client(turn_seconds=0.002)
    with tc as client:
        with client.websocket_connect(url("alice")) as a:
            with client.websocket_connect(url("bob")) as b:
                start_game(a, b)
                while True:  # let the timers play the whole game out
                    msg = a.receive_json()
                    if msg["view"]["phase"] == Phase.GAME_OVER:
                        break
                room = rooms.get("r1")
                assert room is not None  # still here while players are connected
        assert rooms.get("r1") is None  # both left after game over -> cleaned up


def test_unstarted_room_removed_when_its_only_player_leaves() -> None:
    tc, rooms = make_client(turn_seconds=20)
    with tc as client:
        with client.websocket_connect(url("alice")) as a:
            assert a.receive_json() == {"type": "waiting"}
            assert rooms.get("r1") is not None
        assert rooms.get("r1") is None
