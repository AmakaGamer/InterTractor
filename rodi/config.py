"""Runtime settings from environment variables (and the local, gitignored .env)."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, SecretStr, field_validator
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
    # L5 detect prompt version (rodi.damage.vlm_schema.DETECT_PROMPTS); experiments switch it via RODI_L5_DETECT_PROMPT
    l5_detect_prompt: str = "l5-detect-v2"  # E1+E2: v2 kept (tune F1 0.42 -> 0.51)
    # L5 verify policy: "veto" = a confident not_damage drops the item; "promote_only" = verify can only confirm,
    # a not_damage verdict leaves the item pending for the receptionist (experiment l5-E2)
    l5_verify_mode: Literal["veto", "promote_only"] = "promote_only"  # E2: tune F1 0.08 -> 0.42
    # E3b: one extra comparative call per video for lamps/mirrors/wheels (plan A-l5-e3); off until the tune decision
    l5_condition_check: bool = False
    # E5 per-stage models: blank/unset = the stage uses vlm_model (cache keys of existing runs stay valid)
    l5_detect_model: str | None = None
    l5_condition_model: str | None = None
    # E5-D2: what the condition call is shown; "tiles" is consumed by the tiles step (not before S4)
    l5_condition_images: Literal["frames", "tiles"] = "frames"
    # Coarse-to-fine damage location: one zoomed single-image call per final damage moves the evidence box onto the
    # damage, or removes it when the model cannot point at it (rodi/damage/refine.py, D-041)
    l5_refine_boxes: bool = True
    # L2 read strategy (rodi.tyre.sidewall.STRATEGIES; names duplicated here to avoid an import cycle, a test keeps
    # them in sync). Chosen on our dev photos (docs/experiments/l2.md): overview_tiles (D-024) plus a re-read of
    # the photo turned so its text is upright when the first read says it is turned (D-028).
    l2_read_strategy: Literal[
        "baseline", "overview", "overview_tiles", "overview_tiles_upright", "no_tiebreak", "verify_always"
    ] = "overview_tiles_upright"
    # L2 model override: blank/unset = vlm_model. gpt-5.5 reads the small load/speed/DOT text better than the default
    # (docs/experiments/l2.md, D-038); a separate setting so L5 keeps its own model (D-036)
    l2_model: str | None = None
    log_level: str = "INFO"
    use_mocks: bool = False  # RODI_USE_MOCKS=1 forces rodi/mocks.py everywhere (UI work, demos without keys)
    data_dir: Path = Path("data")
    upload_dir: Path = Path("data/uploads")
    output_dir: Path = Path("outputs")
    max_upload_mb: int = Field(default=200, gt=0)

    gemini_api_key: SecretStr | None = Field(default=None, validation_alias="GEMINI_API_KEY")
    openai_api_key: SecretStr | None = Field(default=None, validation_alias="OPENAI_API_KEY")

    @field_validator(
        "vlm_model",
        "vlm_fallback_provider",
        "vlm_fallback_model",
        "l5_detect_model",
        "l5_condition_model",
        "l2_model",
        mode="before",
    )
    @classmethod
    def _blank_is_unset(cls, value: object) -> object:
        """An empty ``RODI_VLM_FALLBACK_PROVIDER=`` means "no fallback" (not env_ignore_empty: that would let
        .env override an explicit empty value on the command line)."""
        if isinstance(value, str) and not value.strip():
            return None
        return value


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Process-wide settings (cached). Tests build ``Settings(...)`` directly instead."""
    return Settings()
