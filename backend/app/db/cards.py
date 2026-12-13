"""Load a franchise's cards from Postgres.

load_cards() -> engine Cards (rules data: id, name, traits). The only bridge between
the DB models and the engine: the engine never imports SQLAlchemy.

load_catalog() -> display data (rarity, image_url) for the browser. Kept out of the
engine and out of game messages: it never changes during a game, so the client
fetches it once from GET /api/cards instead of receiving it on every move.
"""

from collections import defaultdict

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db import models
from app.engine.types import Card


async def load_cards(session: AsyncSession, franchise_id: str) -> list[Card]:
    rows = await session.execute(
        select(
            models.Card.id,
            models.Card.name,
            models.CardTrait.trait_key,
            models.CardTrait.value,
        )
        .join(models.CardTrait, models.CardTrait.card_id == models.Card.id)
        .join(
            models.TraitDef,
            (models.TraitDef.franchise_id == models.CardTrait.franchise_id)
            & (models.TraitDef.key == models.CardTrait.trait_key),
        )
        .where(models.Card.franchise_id == franchise_id)
        # Traits in the pack's display order (trait_defs.sort_order), not alphabetical:
        # dicts keep insertion order, and the UI shows traits in that order.
        .order_by(models.Card.id, models.TraitDef.sort_order)
    )
    names: dict[str, str] = {}
    traits: dict[str, dict[str, int]] = defaultdict(dict)
    for card_id, name, key, value in rows:
        names[card_id] = name
        traits[card_id][key] = value
    return [Card(id=cid, name=names[cid], traits=traits[cid]) for cid in names]


class CatalogCard(BaseModel):
    """Display-only card data (no traits): sent once to browsers, cached, merged by id."""

    id: str
    name: str
    rarity: str
    image_url: str | None


async def load_catalog(session: AsyncSession, franchise_id: str) -> list[CatalogCard]:
    rows = await session.execute(
        select(
            models.Card.id, models.Card.name, models.Card.rarity, models.Card.image_url
        )
        .where(models.Card.franchise_id == franchise_id)
        .order_by(models.Card.id)
    )
    return [
        CatalogCard(id=cid, name=name, rarity=rarity, image_url=image_url)
        for cid, name, rarity, image_url in rows
    ]
