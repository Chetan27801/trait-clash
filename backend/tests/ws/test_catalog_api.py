from fastapi.testclient import TestClient

from app.db.cards import CatalogCard
from app.main import create_app
from app.ws.rooms import RoomManager
from tests.engine.conftest import make_cards


def test_catalog_endpoint_serves_display_data() -> None:
    catalog = [
        CatalogCard(
            id="c00", name="Card 0", rarity="legendary", image_url="/cards/c00.webp"
        ),
        CatalogCard(id="c01", name="Card 1", rarity="common", image_url=None),
    ]
    app = create_app(rooms=RoomManager(make_cards(20)), catalog=catalog)
    with TestClient(app) as client:
        res = client.get("/api/cards")
    assert res.status_code == 200
    assert res.headers["cache-control"] == "public, max-age=300"
    assert res.json() == [c.model_dump() for c in catalog]
