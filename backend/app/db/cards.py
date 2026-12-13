"""Load a franchise's cards from Postgres as engine Cards.

This is the only bridge between the DB models and the engine: the engine never
imports SQLAlchemy, and the DB layer never knows about game rules.
"""

from collections import defaultdict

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
        .where(models.Card.franchise_id == franchise_id)
        .order_by(models.Card.id, models.CardTrait.trait_key)
    )
    names: dict[str, str] = {}
    traits: dict[str, dict[str, int]] = defaultdict(dict)
    for card_id, name, key, value in rows:
        names[card_id] = name
        traits[card_id][key] = value
    return [Card(id=cid, name=names[cid], traits=traits[cid]) for cid in names]
