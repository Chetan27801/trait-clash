import copy
from collections.abc import Callable
from typing import Any

import pytest
from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Card, CardTrait
from scripts.seed import PackIn, seed

Factory = async_sessionmaker[AsyncSession]


async def count(factory: Factory, model: type[Card] | type[CardTrait]) -> int:
    async with factory() as s:
        return (await s.scalar(select(func.count()).select_from(model))) or 0


async def trait_value(factory: Factory, card_id: str, trait_key: str) -> int | None:
    async with factory() as s:
        return await s.scalar(
            select(CardTrait.value).where(
                CardTrait.card_id == card_id, CardTrait.trait_key == trait_key
            )
        )


async def test_seed_is_idempotent(pack: PackIn, session_factory: Factory) -> None:
    await seed(pack, session_factory)
    await seed(pack, session_factory)

    assert await count(session_factory, Card) == len(pack.cards)
    assert await count(session_factory, CardTrait) == len(pack.cards) * len(pack.traits)


async def test_seed_updates_changed_values(
    pack: PackIn, session_factory: Factory
) -> None:
    await seed(pack, session_factory)

    changed = pack.model_copy(deep=True)
    gojo = next(c for c in changed.cards if c.id == "satoru-gojo")
    gojo.traits["speed"] = 42
    await seed(changed, session_factory)

    assert await trait_value(session_factory, "satoru-gojo", "speed") == 42
    assert await count(session_factory, CardTrait) == len(pack.cards) * len(
        pack.traits
    )  # no duplicates


async def test_seed_restores_db_edits(pack: PackIn, session_factory: Factory) -> None:
    """The JSON is the source of truth: a manual DB edit is overwritten by a re-seed."""
    await seed(pack, session_factory)
    async with session_factory() as s, s.begin():
        row = await s.get(CardTrait, ("satoru-gojo", "speed"))
        assert row is not None
        row.value = 1

    await seed(pack, session_factory)

    assert await trait_value(session_factory, "satoru-gojo", "speed") == 95


def _set_out_of_range(d: dict[str, Any]) -> None:
    d["cards"][0]["traits"]["speed"] = 186


def _misspell_key(d: dict[str, Any]) -> None:
    traits = d["cards"][0]["traits"]
    traits["sped"] = traits.pop("speed")


def _bad_rarity(d: dict[str, Any]) -> None:
    d["cards"][0]["rarity"] = "mythic"


def _duplicate_card(d: dict[str, Any]) -> None:
    d["cards"].append(copy.deepcopy(d["cards"][0]))


# No DB needed: validation runs before any I/O, which is the point.
@pytest.mark.parametrize(
    ("mutate", "message"),
    [
        (_set_out_of_range, "speed=186 out of range 0..100"),
        (_misspell_key, "unknown traits \\['sped'\\]"),
        (_bad_rarity, "rarity"),
        (_duplicate_card, "duplicate card ids"),
    ],
    ids=["out-of-range", "misspelled-key", "bad-rarity", "duplicate-card"],
)
def test_invalid_pack_rejected(
    raw_pack: dict[str, Any], mutate: Callable[[dict[str, Any]], None], message: str
) -> None:
    data = copy.deepcopy(raw_pack)
    mutate(data)
    with pytest.raises(ValidationError, match=message):
        PackIn.model_validate(data)
