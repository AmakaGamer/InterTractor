"""Real-API smoke tests (cost a few cents): run explicitly with ``python -m pytest -m llm -q``.

Keys and model ids come from the same sources as the app (environment variables, then the local ``.env``).
Gemini uses ``RODI_VLM_MODEL``; the OpenAI fallback uses ``RODI_OPENAI_MODEL`` (test-only, e.g. ``gpt-5.4-mini``)
so both providers can be checked without editing ``.env`` between runs. A provider without key/model is skipped.
"""

from __future__ import annotations

import io
from pathlib import Path
from typing import Literal

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel
from pydantic_settings import BaseSettings, SettingsConfigDict

from rodi.config import Settings
from rodi.llm import ImageInput, VisionLLM, get_llm_client
from rodi.tyre.vlm_schema import PROMPT_VERSION, SidewallRead, load_prompt

pytestmark = pytest.mark.llm

Provider = Literal["gemini", "openai"]


class _SmokeEnv(BaseSettings):
    """Test-only model id for the OpenAI fallback (the app itself uses RODI_VLM_MODEL for one provider)."""

    model_config = SettingsConfigDict(env_file=".env", env_prefix="RODI_", extra="ignore")
    openai_model: str | None = None


class Reading(BaseModel):
    text: str
    confidence: float


def _jpeg(lines: list[str], size: tuple[int, int] = (480, 160)) -> bytes:
    image = Image.new("RGB", size, "white")
    draw = ImageDraw.Draw(image)
    for i, line in enumerate(lines):
        draw.text((20, 30 + 40 * i), line, fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def _client(provider: Provider, tmp_path: Path) -> VisionLLM:
    base = Settings(llm_cache_dir=tmp_path, vlm_provider=provider)
    key = base.gemini_api_key if provider == "gemini" else base.openai_api_key
    model = base.vlm_model if provider == "gemini" else _SmokeEnv().openai_model
    if key is None or not key.get_secret_value():
        pytest.skip(f"{provider}: API key not set (environment or .env)")
    if not model:
        var = "RODI_VLM_MODEL" if provider == "gemini" else "RODI_OPENAI_MODEL"
        pytest.skip(f"{provider}: {var} not set (environment or .env)")
    return get_llm_client(base.model_copy(update={"vlm_model": model}))


@pytest.mark.parametrize("provider", ["gemini", "openai"])
def test_reads_synthetic_text_and_caches(provider: Provider, tmp_path: Path) -> None:
    client = _client(provider, tmp_path)
    request = {
        "prompt": "Transcribe the text in the image. Give a confidence between 0 and 1.",
        "images": [ImageInput(_jpeg(["DOT 2423"]))],
        "schema": Reading,
        "prompt_version": "smoke-1",
    }
    result = client.generate_structured(**request)  # type: ignore[arg-type]
    assert "2423" in result.text
    assert 0.0 <= result.confidence <= 1.0
    assert list(tmp_path.rglob("*.json")), "response was not cached"
    assert client.generate_structured(**request) == result  # type: ignore[arg-type]  # served from cache


@pytest.mark.parametrize("provider", ["gemini", "openai"])
def test_provider_accepts_the_real_sidewall_schema(provider: Provider, tmp_path: Path) -> None:
    """The L2 schema/prompt are accepted by the provider's structured-output mode (not an accuracy test)."""
    client = _client(provider, tmp_path)
    image = ImageInput(_jpeg(["MICHELIN  205/55 R16 91V  XL", "DOT 4B2X 3423"], size=(640, 200)))
    read = client.generate_structured(
        prompt=load_prompt(), images=[image], schema=SidewallRead, prompt_version=PROMPT_VERSION
    )
    assert isinstance(read, SidewallRead)
