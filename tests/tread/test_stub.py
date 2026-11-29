"""Tests for the M0 tread-depth stub in rodi.tread."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np

from rodi.contracts import FlagCode, Status, TreadResult, TyrePosition
from rodi.tread import measure_tread

# ------------------------------------------------------------------------------- basic contract


def test_returns_tread_result_instance() -> None:
    """measure_tread always returns a TreadResult (Pydantic model from contracts)."""
    result = measure_tread([], element_id="tyre_FL")
    assert isinstance(result, TreadResult)


def test_status_is_unmeasurable_on_empty_input() -> None:
    """Empty image list returns UNMEASURABLE status."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.status == Status.UNMEASURABLE


def test_confidence_is_zero() -> None:
    """Stub confidence must be 0.0 (no evidence at all)."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.confidence == 0.0


def test_needs_verification_is_true() -> None:
    """UNMEASURABLE results always require human verification."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.needs_verification is True


def test_reason_is_non_empty() -> None:
    """Reason field must carry a human-readable explanation."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.reason and len(result.reason) > 0


def test_level_is_3() -> None:
    """TreadResult.level must equal 3 per the contract literal."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.level == 3


# ------------------------------------------------------------------------------- source_files


def test_source_files_populated_with_basenames(tmp_path: Path) -> None:
    """Passing image Paths populates source_files with basenames only (no directory components)."""
    paths = [_write_sharp_jpeg(tmp_path / "tread_FL_1.jpg"), _write_sharp_jpeg(tmp_path / "tread_FL_2.jpg")]
    result = measure_tread(paths, element_id="tyre_FL")
    assert result.source_files == ["tread_FL_1.jpg", "tread_FL_2.jpg"]


def test_source_files_empty_on_no_images() -> None:
    """Empty input produces an empty source_files list."""
    result = measure_tread([], element_id="tyre_FL")
    assert result.source_files == []


# ------------------------------------------------------------------------------- position passthrough


def test_position_is_preserved() -> None:
    """The optional position argument is forwarded to the result."""
    result = measure_tread([], element_id="tyre_RL", position=TyrePosition.RL)
    assert result.position == TyrePosition.RL


def test_position_none_by_default() -> None:
    """When position is omitted it defaults to None."""
    result = measure_tread([], element_id="tyre_RR")
    assert result.position is None


# ------------------------------------------------------------------------------- quality-gate integration


def _write_sharp_jpeg(path: Path, size: int = 1600) -> Path:
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _write_blurry_jpeg(path: Path, size: int = 1600) -> Path:
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    blurred = cv2.GaussianBlur(img, (51, 51), 15)
    cv2.imwrite(str(path), blurred, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def test_sharp_photo_without_coin_is_reference_not_found(tmp_path: Path) -> None:
    """A usable photo with no coin visible: UNMEASURABLE + REFERENCE_NOT_FOUND."""
    path = _write_sharp_jpeg(tmp_path / "sharp.jpg")
    result = measure_tread([path], element_id="tyre_FL")
    assert result.status == Status.UNMEASURABLE
    assert result.reason is not None and "reference not found" in result.reason
    codes = {f.code for f in result.flags}
    assert FlagCode.REFERENCE_NOT_FOUND in codes


def test_blurry_photo_surfaces_blurry_flag(tmp_path: Path) -> None:
    """The quality gate's flags must appear on the result so the UI can explain what to fix."""
    path = _write_blurry_jpeg(tmp_path / "blurry.jpg")
    result = measure_tread([path], element_id="tyre_FL")
    codes = {f.code for f in result.flags}
    assert FlagCode.BLURRY in codes


def test_all_photos_unusable_changes_reason(tmp_path: Path) -> None:
    """When every image fails the gate with a *blocking* flag (e.g. underexposed),
    the reason tells the receptionist to re-shoot. BLURRY is advisory now (D-034)
    and does not drive this branch, so we use an underexposed photo instead."""
    paths = []
    for i in range(2):
        path = tmp_path / f"dark{i}.jpg"
        dark = np.full((1600, 1600, 3), 15, dtype=np.uint8)
        import cv2

        cv2.imwrite(str(path), dark)
        paths.append(path)
    result = measure_tread(paths, element_id="tyre_FL")
    assert result.status == Status.UNMEASURABLE
    assert result.reason is not None and "no usable photos" in result.reason


def test_corrupt_bytes_become_object_not_found_flag(tmp_path: Path) -> None:
    """A file we cannot decode must not raise; it adds OBJECT_NOT_FOUND tagged with the filename."""
    path = tmp_path / "corrupt.jpg"
    path.write_bytes(b"not an image")
    result = measure_tread([path], element_id="tyre_FL")
    codes = {f.code for f in result.flags}
    assert FlagCode.OBJECT_NOT_FOUND in codes
    assert any(f.field == "corrupt.jpg" for f in result.flags if f.code is FlagCode.OBJECT_NOT_FOUND)


def test_mixed_batch_keeps_one_usable_photo(tmp_path: Path) -> None:
    """One usable photo keeps the pipeline running on the real-pipeline path; gate flags still surface."""
    sharp = _write_sharp_jpeg(tmp_path / "sharp.jpg")
    blurry = _write_blurry_jpeg(tmp_path / "blurry.jpg")
    result = measure_tread([sharp, blurry], element_id="tyre_FL")
    # Usable image goes through the real pipeline (no coin -> reference_not_found), not "no usable photos".
    assert result.reason is not None and "no usable photos" not in result.reason
    assert FlagCode.BLURRY in {f.code for f in result.flags}


# ------------------------------------------------------------------------------- service registry


def test_services_uses_real_module_not_mock() -> None:
    """get_services(use_mocks=False) must resolve measure_tread from rodi.tread, not rodi.mocks."""
    from rodi.config import get_settings
    from rodi.services import get_services

    get_settings.cache_clear()
    try:
        services = get_services(use_mocks=False)
        assert "measure_tread" not in services.mocked, (
            "measure_tread is still served by rodi/mocks.py; rodi.tread must expose it"
        )
    finally:
        get_settings.cache_clear()


def test_services_real_function_returns_tread_result() -> None:
    """The function resolved by services also returns a valid TreadResult."""
    from rodi.config import get_settings
    from rodi.services import get_services

    get_settings.cache_clear()
    try:
        services = get_services(use_mocks=False)
        result = services.measure_tread([], element_id="tyre_FL")
        assert isinstance(result, TreadResult)
        assert result.status == Status.UNMEASURABLE
    finally:
        get_settings.cache_clear()
