import socket
from functools import lru_cache
from typing import Literal

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings."""

    database_url: str
    redis_url: str
    env: str = "dev"
    franchise_id: str = "jjk"  # which card pack the game server loads at startup
    turn_seconds: float = 20.0  # time limit per decision
    # "redis": game state shared via Redis, any number of nodes (M3).
    # "memory": state inside this process, single node only (M2; handy for debugging).
    rooms_backend: Literal["redis", "memory"] = "redis"
    # Identifies this process in logs, /health and pub/sub payloads. Containers set it.
    node_id: str = Field(default_factory=socket.gethostname)

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    """Get application settings."""
    return Settings()
