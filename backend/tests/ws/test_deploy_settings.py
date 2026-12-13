"""Settings that matter once the frontend and backend live on different origins."""

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.ws.rooms import RoomManager
from tests.engine.conftest import make_cards

FRONTEND = "https://trait-clash.netlify.app"


def client(origins: list[str]) -> TestClient:
    return TestClient(
        create_app(rooms=RoomManager(make_cards(20)), allowed_origins=origins)
    )


def test_origins_parsing() -> None:
    s = Settings(
        database_url="postgresql://x",
        allowed_origins=f" {FRONTEND}/ , http://localhost:5173",
    )
    assert s.origins == [FRONTEND, "http://localhost:5173"]
    assert Settings(database_url="postgresql://x").origins == []


def test_websocket_from_allowed_origin_is_accepted() -> None:
    with (
        client([FRONTEND]) as c,
        c.websocket_connect("/ws/r?user_id=a", headers={"origin": FRONTEND}) as ws,
    ):
        assert ws.receive_json() == {"type": "waiting"}


@pytest.mark.parametrize("origin", ["https://evil.example", ""])
def test_websocket_from_other_origin_is_rejected(origin: str) -> None:
    headers = {"origin": origin} if origin else {}
    with (
        client([FRONTEND]) as c,
        pytest.raises(WebSocketDisconnect) as exc,
        c.websocket_connect("/ws/r?user_id=a", headers=headers) as ws,
    ):
        ws.receive_json()
    assert exc.value.code == 1008


def test_no_allowlist_means_any_origin_in_dev() -> None:
    with (
        client([]) as c,
        c.websocket_connect("/ws/r?user_id=a", headers={"origin": "http://x"}) as ws,
    ):
        assert ws.receive_json() == {"type": "waiting"}


def test_cors_for_the_card_catalog() -> None:
    with client([FRONTEND]) as c:
        ok = c.get("/api/cards", headers={"origin": FRONTEND})
        bad = c.get("/api/cards", headers={"origin": "https://evil.example"})
    assert ok.headers["access-control-allow-origin"] == FRONTEND
    assert "access-control-allow-origin" not in bad.headers


def test_livez_touches_nothing() -> None:
    with client([]) as c:
        res = c.get("/livez")
    assert res.status_code == 200 and res.json()["status"] == "ok"


def test_health_without_redis_reports_not_configured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The free single-instance deploy has no Redis: health must not call it a failure."""
    no_redis = Settings(database_url="postgresql://x", redis_url=None)
    monkeypatch.setattr("app.main.get_settings", lambda: no_redis)
    with TestClient(create_app(rooms=RoomManager(make_cards(20)))) as c:
        body = c.get("/health").json()
    assert body["redis"] == "not configured"


def test_redis_backend_without_url_fails_fast(monkeypatch: pytest.MonkeyPatch) -> None:
    no_redis = Settings(database_url="postgresql://x", redis_url=None)
    monkeypatch.setattr("app.main.get_settings", lambda: no_redis)
    app = create_app(cards=make_cards(20), backend="redis")
    with pytest.raises(RuntimeError, match="needs REDIS_URL"), TestClient(app):
        pass
