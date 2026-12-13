import socket
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings."""

    database_url: str
    # Optional: only needed with rooms_backend="redis". The single free Render
    # instance runs the in-memory backend and needs no Redis at all.
    redis_url: str | None = None
    env: str = "dev"
    franchise_id: str = "jjk"  # which card pack the game server loads at startup
    turn_seconds: float = 20.0  # time limit per decision
    # "redis": game state shared via Redis, any number of nodes (M3).
    # "memory": state inside this process, single node only (M2; handy for debugging).
    rooms_backend: Literal["redis", "memory"] = "redis"
    # Identifies this process in logs, /health and pub/sub payloads. Containers set it.
    node_id: str = Field(default_factory=socket.gethostname)
    # Comma-separated browser origins allowed to call the API and open WebSockets,
    # e.g. "https://trait-clash.netlify.app". Empty = allow any (local dev only).
    allowed_origins: str = ""

    @property
    def origins(self) -> list[str]:
        return [
            o.strip().rstrip("/") for o in self.allowed_origins.split(",") if o.strip()
        ]

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    """Get application settings."""
    return Settings()
