import json
from collections.abc import AsyncIterator, Iterator
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine
from testcontainers.community.postgres import PostgresContainer

from app.db.base import Base
from scripts.seed import PackIn

PACK_PATH = Path(__file__).resolve().parent.parent / "seed" / "jjk_v1.json"


# Sync + session-scoped: one container for the whole run (startup takes seconds).
# Kept sync on purpose so it isn't tied to any one test's event loop.
@pytest.fixture(scope="session")
def pg_url() -> Iterator[str]:
    with PostgresContainer("postgres:16", driver="asyncpg") as pg:
        yield pg.get_connection_url()


# Function-scoped: fresh schema per test, so tests can't see each other's rows.
@pytest.fixture
async def session_factory(pg_url: str) -> AsyncIterator[async_sessionmaker[AsyncSession]]:
    engine = create_async_engine(pg_url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    yield async_sessionmaker(engine, expire_on_commit=False)
    await engine.dispose()


@pytest.fixture(scope="session")
def raw_pack() -> dict[str, Any]:
    """The real pack file as a plain dict. Tests must deepcopy before mutating."""
    return json.loads(PACK_PATH.read_text())


@pytest.fixture
def pack(raw_pack: dict[str, Any]) -> PackIn:
    return PackIn.model_validate(raw_pack)
