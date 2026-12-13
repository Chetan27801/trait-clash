import asyncio
from collections.abc import AsyncIterator, Coroutine, Sequence
from contextlib import asynccontextmanager
from typing import Any, Literal

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text

from app.config import get_settings
from app.db.cards import CatalogCard, load_cards, load_catalog
from app.db.session import SessionLocal, engine
from app.engine.setup import DEFAULT_CONFIG
from app.engine.types import Card
from app.store.fanout import RedisFanout
from app.store.redis_rooms import RedisRoomManager
from app.ws.endpoint import router as ws_router
from app.ws.fanout import Fanout, LocalFanout
from app.ws.hub import ConnectionHub
from app.ws.rooms import RoomManager, Rooms
from app.ws.timers import TurnTimers


def create_app(
    rooms: Rooms | None = None,
    catalog: list[CatalogCard] | None = None,
    *,
    cards: Sequence[Card] | None = None,
    backend: Literal["redis", "memory"] | None = None,
    redis_url: str | None = None,
    node_id: str | None = None,
    allowed_origins: list[str] | None = None,
) -> FastAPI:
    """Build the app.

    Production: everything comes from settings and the database.
    Tests: pass `rooms` (a ready Rooms, delivered locally), or `cards` + `backend`
    (+ `redis_url`, `node_id`) to build a real node without Postgres.
    """
    settings = get_settings()
    origins = allowed_origins if allowed_origins is not None else settings.origins

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        # startup: shared clients and game state, created once
        app.state.node_id = node_id or settings.node_id
        url = redis_url or settings.redis_url
        redis = Redis.from_url(url, decode_responses=True) if url else None
        app.state.redis = redis
        app.state.hub = ConnectionHub()

        redis_fanout: RedisFanout | None = None
        fanout: Fanout
        if rooms is not None:
            app.state.rooms = rooms
            fanout = LocalFanout(app.state.hub)
        else:
            pool = list(cards) if cards is not None else await _load_cards()
            if (backend or settings.rooms_backend) == "redis":
                if redis is None:
                    raise RuntimeError("ROOMS_BACKEND=redis needs REDIS_URL")
                app.state.rooms = RedisRoomManager(
                    redis, pool, turn_seconds=settings.turn_seconds
                )
                redis_fanout = RedisFanout(redis, app.state.hub, app.state.node_id)
                await redis_fanout.start()
                fanout = redis_fanout
            else:
                app.state.rooms = RoomManager(pool, turn_seconds=settings.turn_seconds)
                fanout = LocalFanout(app.state.hub)
        app.state.fanout = fanout

        if catalog is not None:
            app.state.catalog = catalog
        elif rooms is not None or cards is not None:
            app.state.catalog = []  # injected = a run without a database
        else:
            app.state.catalog = await _load_catalog()

        app.state.timers = TurnTimers(app.state.rooms, app.state.hub, fanout)
        yield
        # shutdown: stop timers first so none fires against closed clients
        app.state.timers.cancel_all()
        if redis_fanout is not None:
            await redis_fanout.stop()
        if redis is not None:
            await redis.aclose()
        await engine.dispose()

    app = FastAPI(title="Trait Clash", lifespan=lifespan)
    # Browsers on another origin (the frontend on Netlify) may read the card
    # catalog. WebSockets aren't covered by CORS; endpoint.py checks Origin itself.
    app.state.allowed_origins = origins
    if origins:
        app.add_middleware(CORSMiddleware, allow_origins=origins, allow_methods=["GET"])
    app.add_api_route("/livez", livez, methods=["GET"])
    app.add_api_route("/health", health, methods=["GET"])
    app.add_api_route("/api/cards", card_catalog, methods=["GET"])
    app.include_router(ws_router)
    return app


async def _load_cards() -> list[Card]:
    """Cards only change when re-seeded, so load them once instead of per game."""
    franchise_id = get_settings().franchise_id
    async with SessionLocal() as session:
        cards = await load_cards(session, franchise_id)
    needed = 2 * DEFAULT_CONFIG.deck_size
    if len(cards) < needed:
        # Fail at startup, not when the first game starts.
        raise RuntimeError(
            f"franchise '{franchise_id}' has {len(cards)} cards, need {needed}. "
            "Run: uv run python -m scripts.seed seed/jjk_v1.json"
        )
    return cards


async def _load_catalog() -> list[CatalogCard]:
    async with SessionLocal() as session:
        return await load_catalog(session, get_settings().franchise_id)


async def card_catalog(request: Request, response: Response) -> list[CatalogCard]:
    """Display data for every card (rarity, image). Static per deploy, so cacheable."""
    response.headers["Cache-Control"] = "public, max-age=300"
    catalog: list[CatalogCard] = request.app.state.catalog
    return catalog


async def check_postgres() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT 1"))


async def check_redis(redis: Redis) -> None:
    await redis.ping()


async def _not_configured() -> str:
    return "not configured"


async def run_check(check: Coroutine[Any, Any, None], timeout: float = 3.0) -> str:
    try:
        await asyncio.wait_for(check, timeout=timeout)
        return "ok"
    except Exception as e:  # noqa: BLE001 - any failure means "unhealthy", reported as text
        return f"error: {e!s}"


async def livez(request: Request) -> dict[str, str]:
    """Liveness only: no database or Redis calls.

    Hosting platforms poll their health-check path constantly. If that path touched
    Postgres, Neon's free compute could never scale to zero and would burn through
    its monthly compute hours. Use /livez for the platform, /health for humans.
    """
    return {"status": "ok", "node": request.app.state.node_id}


async def health(request: Request) -> JSONResponse:
    """Readiness with details: can we reach Postgres (and Redis, if configured)?"""
    redis_client: Redis | None = request.app.state.redis
    pg, redis = await asyncio.gather(
        run_check(check_postgres()),
        run_check(check_redis(redis_client)) if redis_client else _not_configured(),
    )
    healthy = pg == "ok" and redis in ("ok", "not configured")
    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "node": request.app.state.node_id,
            "postgres": pg,
            "redis": redis,
        },
    )


app = create_app()
