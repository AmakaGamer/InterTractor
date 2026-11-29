"""Mock L5 evidence is real, servable JPEGs under output_dir/l5/mock (C's artifacts route serves l5/... only)."""

from __future__ import annotations

from pathlib import Path

import pytest

from rodi import mocks
from rodi.config import get_settings
from rodi.report.artifacts import allowed_refs, make_image_source


@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setenv("RODI_OUTPUT_DIR", str(tmp_path))
    get_settings.cache_clear()
    return tmp_path


def test_mock_walkaround_evidence_resolves_through_the_artifacts_source(out_dir: Path) -> None:
    result = mocks.analyse_walkaround(Path("video.mp4"), element_id="w1")
    refs = list(allowed_refs(result))
    assert refs and all(ref.startswith(mocks.MOCK_ARTIFACT_PREFIX + "/") for ref in refs)
    source = make_image_source(out_dir, refs)
    for ref in refs:
        data = source(ref)
        assert data is not None and data[:3] == b"\xff\xd8\xff"  # a real JPEG, not "image not available"


def test_mock_artifacts_are_written_once_and_reused(out_dir: Path) -> None:
    mocks.analyse_walkaround(Path("video.mp4"), element_id="w1")
    hero = out_dir / mocks.MOCK_ARTIFACT_PREFIX / "hero.jpg"
    stamp = hero.stat().st_mtime_ns
    mocks.analyse_walkaround(Path("video.mp4"), element_id="w2")
    assert hero.stat().st_mtime_ns == stamp


def test_unwritable_output_dir_still_returns_a_valid_result(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    blocker = tmp_path / "file"
    blocker.write_text("not a directory")
    monkeypatch.setenv("RODI_OUTPUT_DIR", str(blocker))
    get_settings.cache_clear()
    result = mocks.analyse_walkaround(Path("video.mp4"), element_id="w1")
    assert result.damages and result.damages[0].evidence[0].frame_ref.startswith("l5/mock/")
