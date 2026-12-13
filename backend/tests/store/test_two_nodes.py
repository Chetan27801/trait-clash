"""End to end: two complete app instances ("node A" and "node B") share one Redis.
Alice's socket is on A, Bob's on B, and they play a full game over real WebSockets.

Each TestClient runs its app in its own thread and event loop with its own Redis
connections, which is as close to two containers as an in-process test gets.
"""

from collections.abc import Iterator
from typing import Any

import pytest
import redis as sync_redis
from fastapi.testclient import TestClient
from starlette.testclient import WebSocketTestSession

from app.engine.types import Phase
from app.main import create_app
from tests.engine.conftest import make_cards
from tests.ws.bots import choose


def make_node(redis_url: str, node_id: str) -> TestClient:
    app = create_app(
        cards=make_cards(20), backend="redis", redis_url=redis_url, node_id=node_id
    )
    return TestClient(app)


@pytest.fixture
def two_nodes(redis_url: str) -> Iterator[tuple[TestClient, TestClient]]:
    sync_redis.Redis.from_url(redis_url).flushdb()
    with make_node(redis_url, "A") as a, make_node(redis_url, "B") as b:
        yield a, b


def url(user: str, room: str = "duel") -> str:
    return f"/ws/{room}?user_id={user}"


def test_health_reports_the_node(two_nodes: tuple[TestClient, TestClient]) -> None:
    a, b = two_nodes
    # Postgres isn't running in this test, so status is "degraded"; the node id is what matters.
    assert a.get("/health").json()["node"] == "A"
    assert b.get("/health").json()["node"] == "B"


def test_game_start_reaches_a_player_on_the_other_node(
    two_nodes: tuple[TestClient, TestClient],
) -> None:
    a, b = two_nodes
    with a.websocket_connect(url("alice")) as alice:
        assert alice.receive_json() == {"type": "waiting"}
        with b.websocket_connect(url("bob")) as bob:
            # Bob's join on B starts the game; Alice on A hears about it via pub/sub.
            assert alice.receive_json()["view"]["you"] == 0
            assert bob.receive_json()["view"]["you"] == 1


def test_full_game_with_players_on_different_nodes(
    two_nodes: tuple[TestClient, TestClient],
) -> None:
    a, b = two_nodes
    with a.websocket_connect(url("alice")) as alice:
        # Join in order: wait for alice's join to finish before bob connects.
        assert alice.receive_json() == {"type": "waiting"}
        with b.websocket_connect(url("bob")) as bob:
            sockets: dict[int, WebSocketTestSession] = {0: alice, 1: bob}
            latest: dict[int, dict[str, Any]] = {
                0: alice.receive_json()["view"],
                1: bob.receive_json()["view"],
            }
            moves = 0
            while latest[0]["phase"] != Phase.GAME_OVER:
                mover = 0 if latest[0]["your_turn"] else 1
                sockets[mover].send_json(choose(latest[mover]).model_dump())
                msgs = {p: s.receive_json() for p, s in sockets.items()}
                assert all(m["type"] == "state" for m in msgs.values()), msgs
                # Both nodes delivered the same move.
                assert msgs[0]["events"] == msgs[1]["events"]
                assert msgs[0]["view"]["version"] == msgs[1]["view"]["version"]
                latest = {p: m["view"] for p, m in msgs.items()}
                moves += 1
                assert moves < 200
            assert latest[0]["winner"] == latest[1]["winner"]


def test_simultaneous_joins_on_two_nodes_start_one_game(
    two_nodes: tuple[TestClient, TestClient],
) -> None:
    """Both joins race. Exactly one node creates the game; the other joiner may get
    the version-0 state twice (own join + the winner's broadcast). Clients accept a
    repeated version, so that's harmless. Nobody sees an error."""
    a, b = two_nodes
    with (
        a.websocket_connect(url("alice", "race")) as alice,
        b.websocket_connect(url("bob", "race")) as bob,
    ):
        for sock, seat in ((alice, 0), (bob, 1)):
            msg = sock.receive_json()
            while msg["type"] == "waiting":
                msg = sock.receive_json()
            assert msg["type"] == "state"
            assert (msg["view"]["you"], msg["view"]["version"]) == (seat, 0)


def test_illegal_move_error_stays_with_the_sender(
    two_nodes: tuple[TestClient, TestClient],
) -> None:
    a, b = two_nodes
    with a.websocket_connect(url("alice")) as alice:
        assert alice.receive_json() == {"type": "waiting"}  # join in order
        with b.websocket_connect(url("bob")) as bob:
            view = alice.receive_json()["view"]
            bob.receive_json()
            bob.send_json({"type": "call"})  # not bob's turn
            assert bob.receive_json()["code"] == "wrong_phase"
            # If alice had been sent the error, it would arrive before this state.
            card = view["hand"][0]["id"]
            alice.send_json(
                {"type": "attack", "card_id": card, "trait": "a", "bet": 10}
            )
            assert alice.receive_json()["type"] == "state"
            assert bob.receive_json()["type"] == "state"
