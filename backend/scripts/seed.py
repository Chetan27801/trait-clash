"""Seed a franchise pack (JSON) into Postgres.

Usage (from backend/):
    uv run python -m scripts.seed seed/jjk_v1.json

Idempotent: every table is upserted, so running twice is safe and
changed values in the JSON update existing rows. Rows removed from the
JSON are NOT deleted.
"""

import asyncio
import sys
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ValidationError, model_validator
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.models import Card, CardTrait, Franchise, TraitDef
from app.db.session import SessionLocal, engine

Rarity = Literal["common", "uncommon", "rare", "epic", "legendary"]


# ---------- 1. shape of the JSON ----------
class TraitIn(BaseModel):
    key: str
    label: str
    min: int = 0
    max: int = 100

    @model_validator(mode="after")
    def check_min_max(self) -> "TraitIn":
        if self.min >= self.max:
            raise ValueError(f"trait '{self.key}': min ({self.min}) must be < max ({self.max})")
        return self


class CardIn(BaseModel):
    id: str
    name: str
    rarity: Rarity
    image_url: str | None = None
    traits: dict[str, int]  # trait key -> value


class PackIn(BaseModel):
    id: str
    name: str
    version: int
    traits: list[TraitIn]
    cards: list[CardIn]

    @model_validator(mode="after")
    def check_cards(self) -> "PackIn":
        errors: list[str] = []
        bounds = {t.key: (t.min, t.max) for t in self.traits}
        expected = set(bounds)

        if len(bounds) != len(self.traits):
            errors.append("pack has duplicate trait keys")

        ids = [c.id for c in self.cards]
        if dupes := {i for i in ids if ids.count(i) > 1}:
            errors.append(f"duplicate card ids: {sorted(dupes)}")

        for card in self.cards:
            got = set(card.traits)
            if missing := expected - got:
                errors.append(f"card '{card.id}': missing traits {sorted(missing)}")
            if extra := got - expected:
                errors.append(f"card '{card.id}': unknown traits {sorted(extra)}")
            for key in sorted(got & expected):
                lo, hi = bounds[key]
                value = card.traits[key]
                if not lo <= value <= hi:
                    errors.append(f"card '{card.id}': {key}={value} out of range {lo}..{hi}")

        if errors:
            raise ValueError("\n".join(errors))
        return self


# ---------- 2. upsert, parents before children, one transaction ----------
async def seed(
    pack: PackIn,
    session_factory: async_sessionmaker[AsyncSession] = SessionLocal,
) -> None:
    """Upsert the pack. `session_factory` is injectable so tests can point at a test DB."""
    async with session_factory() as s, s.begin():
        # franchise
        f_stmt = insert(Franchise).values(id=pack.id, name=pack.name, version=pack.version)
        await s.execute(
            f_stmt.on_conflict_do_update(
                index_elements=[Franchise.id],
                set_={"name": f_stmt.excluded.name, "version": f_stmt.excluded.version},
            )
        )

        # trait_defs: JSON order becomes sort_order
        t_stmt = insert(TraitDef).values(
            [
                {
                    "franchise_id": pack.id,
                    "key": t.key,
                    "label": t.label,
                    "min_value": t.min,
                    "max_value": t.max,
                    "sort_order": i,
                }
                for i, t in enumerate(pack.traits)
            ]
        )
        await s.execute(
            t_stmt.on_conflict_do_update(
                index_elements=[TraitDef.franchise_id, TraitDef.key],
                set_={
                    "label": t_stmt.excluded.label,
                    "min_value": t_stmt.excluded.min_value,
                    "max_value": t_stmt.excluded.max_value,
                    "sort_order": t_stmt.excluded.sort_order,
                },
            )
        )

        # cards: franchise_id and created_at are deliberately not updated
        c_stmt = insert(Card).values(
            [
                {
                    "id": c.id,
                    "franchise_id": pack.id,
                    "name": c.name,
                    "rarity": c.rarity,
                    "image_url": c.image_url,
                }
                for c in pack.cards
            ]
        )
        await s.execute(
            c_stmt.on_conflict_do_update(
                index_elements=[Card.id],
                set_={
                    "name": c_stmt.excluded.name,
                    "rarity": c_stmt.excluded.rarity,
                    "image_url": c_stmt.excluded.image_url,
                },
            )
        )

        # card_traits: flatten cards x traits
        ct_stmt = insert(CardTrait).values(
            [
                {"card_id": c.id, "trait_key": key, "franchise_id": pack.id, "value": value}
                for c in pack.cards
                for key, value in c.traits.items()
            ]
        )
        await s.execute(
            ct_stmt.on_conflict_do_update(
                index_elements=[CardTrait.card_id, CardTrait.trait_key],
                set_={"value": ct_stmt.excluded.value},
            )
        )


# ---------- 3. entry point ----------
async def _run(pack: PackIn) -> None:
    try:
        await seed(pack)
    finally:
        await engine.dispose()


def main() -> None:
    if len(sys.argv) != 2:
        print("usage: python -m scripts.seed <pack.json>", file=sys.stderr)
        sys.exit(2)
    try:
        pack = PackIn.model_validate_json(Path(sys.argv[1]).read_text())
    except ValidationError as e:
        print(f"invalid pack:\n{e}", file=sys.stderr)
        sys.exit(1)
    asyncio.run(_run(pack))
    print(f"seeded '{pack.id}': {len(pack.traits)} traits, {len(pack.cards)} cards")


if __name__ == "__main__":
    main()
