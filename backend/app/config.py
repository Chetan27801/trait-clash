from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """Application settings."""

    database_url: str
    redis_url: str
    env: str = "dev"
    franchise_id: str = "jjk"  # which card pack the game server loads at startup
    turn_seconds: float = 20.0  # time limit per decision

    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8")


@lru_cache
def get_settings() -> Settings:
    """Get application settings."""
    return Settings()
