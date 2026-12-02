import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from redis.asyncio import Redis
from sqlalchemy import text


from app.config import get_settings
from app.db.session import engine


@asynccontextmanager
async def lifespan(app: FastAPI):
    #startup: create shared client once
    app.state.redis = Redis.from_url(get_settings().redis_url, decode_responses=True)

    yield
    #shutdown: close shared client cleanly
    await app.state.redis.aclose()
    await engine.dispose()


app = FastAPI(title="Trait Clash" ,lifespan=lifespan)

async def check_postgres() -> None:
    async with engine.begin() as conn:
        await conn.execute(text("SELECT 1"))

async def check_redis(redis: Redis) -> None:
        await redis.ping()

async def run_check(check, timeout: float =3.0) -> str:
    try:
        await asyncio.wait_for(check, timeout=timeout)
        return "ok"
    except Exception as e:
        return f"error: {str(e)}"


@app.get("/health")
async def health(request: Request) -> JSONResponse:
    pg, redis = await asyncio.gather(
        run_check(check_postgres()),
        run_check(check_redis(request.app.state.redis)),
    )

    healthy = pg == "ok" and redis == "ok"

    return JSONResponse(
        status_code=200 if healthy else 503,
        content={
            "status": "ok" if healthy else "degraded",
            "postgres": pg,
            "redis": redis,
        }
    )
    


