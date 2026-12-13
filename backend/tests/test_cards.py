from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.cards import load_cards, load_catalog
from app.engine.setup import new_game
from scripts.seed import PackIn, seed


async def test_load_cards_matches_the_pack(
    pack: PackIn, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await seed(pack, session_factory)
    async with session_factory() as s:
        cards = await load_cards(s, pack.id)

    assert len(cards) == len(pack.cards)
    loaded = {c.id: c for c in cards}
    for card in pack.cards:
        assert loaded[card.id].name == card.name
        assert loaded[card.id].traits == card.traits


async def test_loaded_cards_can_start_a_game(
    pack: PackIn, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await seed(pack, session_factory)
    async with session_factory() as s:
        cards = await load_cards(s, pack.id)
    new_game(cards, seed=1)  # validates pool size, unique ids, matching trait keys


async def test_unknown_franchise_loads_nothing(
    session_factory: async_sessionmaker[AsyncSession],
) -> None:
    async with session_factory() as s:
        assert await load_cards(s, "no-such-franchise") == []


async def test_load_catalog_has_display_fields(
    pack: PackIn, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await seed(pack, session_factory)
    async with session_factory() as s:
        catalog = await load_catalog(s, pack.id)
    by_id = {c.id: c for c in catalog}
    assert len(by_id) == len(pack.cards)
    for card in pack.cards:
        assert by_id[card.id].rarity == card.rarity
        assert by_id[card.id].image_url == card.image_url


async def test_traits_come_back_in_pack_order(
    pack: PackIn, session_factory: async_sessionmaker[AsyncSession]
) -> None:
    await seed(pack, session_factory)
    async with session_factory() as s:
        cards = await load_cards(s, pack.id)
    expected = [t.key for t in pack.traits]  # sort_order = position in the JSON
    assert all(list(c.traits) == expected for c in cards)
