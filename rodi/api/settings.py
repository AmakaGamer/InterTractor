"""API settings, read from environment variables (prefix ``RODI_API_``) or ``.env``."""

from __future__ import annotations

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class ApiSettings(BaseSettings):
    """Runtime configuration for the FastAPI backend."""

    model_config = SettingsConfigDict(env_prefix="RODI_API_", env_file=".env", extra="ignore")

    # Origins allowed by CORS. The Android app doesn't need CORS; this is only for browser clients on the demo LAN.
    cors_origins: list[str] = []
    # True while the domain modules (contracts, tyre, tread, damage) are still mocks.
    mocks: bool = True


@lru_cache
def get_settings() -> ApiSettings:
    """Return the cached settings instance."""
    return ApiSettings()
