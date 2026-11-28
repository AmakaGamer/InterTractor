"""Real-API smoke test (costs money): run explicitly with ``python -m pytest -m llm -q``."""

from __future__ import annotations

import io
import os
from pathlib import Path

import pytest
from PIL import Image, ImageDraw
from pydantic import BaseModel

from rodi.config import Settings
from rodi.llm import ImageInput, get_llm_client

pytestmark = pytest.mark.llm


class Reading(BaseModel):
    text: str
    confidence: float


def _synthetic_jpeg() -> bytes:
    image = Image.new("RGB", (320, 120), "white")
    ImageDraw.Draw(image).text((20, 40), "DOT 2423", fill="black")
    buffer = io.BytesIO()
    image.save(buffer, format="JPEG", quality=85)
    return buffer.getvalue()


def test_gemini_reads_synthetic_text(tmp_path: Path) -> None:
    if not os.environ.get("GEMINI_API_KEY") or not os.environ.get("RODI_VLM_MODEL"):
        pytest.skip("GEMINI_API_KEY and RODI_VLM_MODEL are required")
    settings = Settings(_env_file=None, llm_cache_dir=tmp_path)
    settings = settings.model_copy(update={"vlm_provider": "gemini"})
    client = get_llm_client(settings)
    result = client.generate_structured(
        prompt="Transcribe the text in the image. Give a confidence between 0 and 1.",
        images=[ImageInput(_synthetic_jpeg())],
        schema=Reading,
        prompt_version="smoke-1",
    )
    assert "2423" in result.text
