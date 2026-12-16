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
    # Redis for the task queue (arq) and event pub/sub, e.g. redis://127.0.0.1:6379/0 (127.0.0.1, not localhost: on Windows localhost tries IPv6 first).
    # Unset: tasks run inline in the API process and events stay in-process.
    redis_url: str | None = None
    access_token_ttl_seconds: int = 900
    refresh_token_ttl_seconds: int = 60 * 60 * 24 * 30
    step_up_ttl_seconds: int = 300
    cors_origins: list[str] = []
    # Web Push (VAPID). Both keys unset: reminders still appear in open tabs, but nothing is pushed.
    # Generate with: python -m kruggar.vapid
    vapid_private_key: str | None = None
    vapid_public_key: str | None = None
    vapid_subject: str | None = None  # "mailto:you@example.com" or an https URL, sent to push services
    # How often due reminders are swept. In worker mode the worker sweeps; inline the API does. 0 disables the inline loop.
    reminder_sweep_seconds: float = 15


@lru_cache
def get_settings() -> Settings:
    return Settings()  # type: ignore[call-arg]
