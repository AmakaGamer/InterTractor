"""Runtime settings from environment variables (and the local, gitignored .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """All tunables in one place. Keys are SecretStr: never log or return them."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="RODI_", extra="ignore")

    vlm_provider: Literal["gemini", "openai", "local", "fake"] = "gemini"
    vlm_model: str | None = None  # chosen id recorded in DECISIONS + README; never hardcoded
    # Optional second provider used when the primary is down (circuit breaker in rodi.llm.FallbackVisionClient).
    vlm_fallback_provider: Literal["gemini", "openai"] | None = None
    vlm_fallback_model: str | None = None
    llm_cache_dir: Path = Path("data/cache/llm")
    log_level: str = "INFO"
    use_mocks: bool = False  # RODI_USE_MOCKS=1 forces rodi/mocks.py everywhere (UI work, demos without keys)
    data_dir: Path = Path("data")
    upload_dir: Path = Path("data/uploads")
    output_dir: Path = Path("outputs")
    max_upload_mb: int = Field(default=200, gt=0)

    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings (cached). Tests build ``Settings(...)`` directly instead."""
    return Settings()
