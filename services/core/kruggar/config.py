"""Process configuration.

Only secrets and infrastructure live in env vars. Feature configuration (model choice,
auto-approved tools, timezone, ...) lives in DB columns (see user_settings).
"""

from functools import lru_cache

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_prefix="KRUGGAR_", env_file=".env", extra="ignore")

    database_url: str = Field(description="e.g. postgresql+asyncpg://user:pass@host/db")
    jwt_secret: str = Field(min_length=32)
    # One or more comma-separated Fernet keys; the first encrypts, all decrypt (rotation).
    data_encryption_keys: str
    gemini_api_key: str | None = None
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 30
    step_up_ttl_seconds: int = 300
    cors_origins: list[str] = []


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
