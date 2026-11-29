"""API settings, read from environment variables (prefix ``RODI_API_``) or ``.env``."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class ApiSettings(BaseSettings):
    """Runtime configuration for the FastAPI backend."""

    model_config = SettingsConfigDict(env_prefix="RODI_API_", env_file=".env", extra="ignore")

    # Origins allowed by CORS. The Android app doesn't need CORS; this is only for browser clients on the demo LAN.
    cors_origins: list[str] = []
    # One JSON file per inspection. Created lazily by the store, never at import time.
    inspections_dir: Path = Path("data/inspections")
    # Root of the L5 evidence frames/crops served by the artifacts route. None -> ``rodi.config.Settings.output_dir``.
    artifacts_dir: Path | None = None
    # Uploaded photos/videos, stored under server-generated names.
    upload_dir: Path = Path("data/uploads")
    # Per-file size caps in MiB (guesses sized for phone photos / short walk-around clips).
    max_image_mb: int = Field(default=15, gt=0)
    max_video_mb: int = Field(default=200, gt=0)
    # Bounds concurrent background jobs (CPU and API spend).
    max_concurrent_jobs: int = Field(default=2, gt=0)
    # Unfinished (queued + running) jobs accepted before answering 429; protects disk and API spend (guess).
    max_pending_jobs: int = Field(default=50, gt=0)
    # Half-width (mm) of the interval stored for a hand-typed tread depth: the gauge resolution.
    # Value is a guess, to agree with B (tread owner); it decides when a typed depth is "near a threshold".
    manual_tread_uncertainty_mm: float = Field(default=0.5, gt=0)
    # Customer-report branding (L4). None name -> the localised default "Tu taller"/"El teu taller".
    report_workshop_name: str | None = Field(default=None, max_length=80)
    # PNG/JPG logo; validated at render time and skipped if unreadable.
    report_logo_path: Path | None = None
    report_footer_note: str | None = Field(default=None, max_length=200)


@lru_cache
def get_settings() -> ApiSettings:
    """Return the cached settings instance."""
    return ApiSettings()
