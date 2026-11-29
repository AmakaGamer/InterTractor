"""Settings parsing: blank optional values mean "unset"; invalid values still fail."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from rodi.config import Settings


@pytest.mark.parametrize("raw", ["", "   "])
def test_empty_fallback_provider_means_no_fallback(monkeypatch: pytest.MonkeyPatch, raw: str) -> None:
    monkeypatch.setenv("RODI_VLM_FALLBACK_PROVIDER", raw)
    monkeypatch.setenv("RODI_VLM_FALLBACK_MODEL", raw)
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.vlm_fallback_provider is None and cfg.vlm_fallback_model is None


def test_empty_fallback_gives_a_plain_client(monkeypatch: pytest.MonkeyPatch) -> None:
    from rodi.llm import FakeLLMClient, FallbackVisionClient, get_llm_client

    monkeypatch.setenv("RODI_VLM_PROVIDER", "fake")
    monkeypatch.setenv("RODI_VLM_FALLBACK_PROVIDER", "")
    client = get_llm_client(Settings(_env_file=None))  # type: ignore[call-arg]
    assert isinstance(client, FakeLLMClient) and not isinstance(client, FallbackVisionClient)


def test_valid_fallback_kept_and_bogus_still_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RODI_VLM_FALLBACK_PROVIDER", "openai")
    assert Settings(_env_file=None).vlm_fallback_provider == "openai"  # type: ignore[call-arg]
    monkeypatch.setenv("RODI_VLM_FALLBACK_PROVIDER", "bogus")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]


def test_l5_stage_models_blank_is_unset_and_images_default_frames(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RODI_L5_DETECT_MODEL", "  ")
    monkeypatch.setenv("RODI_L5_CONDITION_MODEL", "m-x")
    cfg = Settings(_env_file=None)  # type: ignore[call-arg]
    assert cfg.l5_detect_model is None and cfg.l5_condition_model == "m-x"
    assert cfg.l5_condition_images == "frames"


def test_l5_condition_images_rejects_unknown_value(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RODI_L5_CONDITION_IMAGES", "mosaic")
    with pytest.raises(ValidationError):
        Settings(_env_file=None)  # type: ignore[call-arg]
    monkeypatch.setenv("RODI_L5_CONDITION_IMAGES", "tiles")
    assert Settings(_env_file=None).l5_condition_images == "tiles"  # type: ignore[call-arg]


def test_l2_model_blank_is_unset(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("RODI_L2_MODEL", " ")
    assert Settings(_env_file=None).l2_model is None  # type: ignore[call-arg]
    monkeypatch.setenv("RODI_L2_MODEL", "m-l2")
    assert Settings(_env_file=None).l2_model == "m-l2"  # type: ignore[call-arg]
