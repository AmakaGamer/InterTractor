"""Tests for rodi.tread.quality — synthetic images exercise every flag path."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest

from rodi.contracts import FlagCode
from rodi.errors import InputQualityError
from rodi.tread.quality import (
    BLURRY_LAPLACIAN_VAR,
    MIN_SHORT_SIDE_PX,
    check_image,
)


def _write_jpeg(path: Path, bgr: np.ndarray, quality: int = 95) -> Path:
    cv2.imwrite(str(path), bgr, [cv2.IMWRITE_JPEG_QUALITY, quality])
    return path


def _sharp_tread_like(size: int = 1600) -> np.ndarray:
    """Alternating black/light stripes: plenty of edges → high Laplacian variance."""
    img = np.full((size, size, 3), 128, dtype=np.uint8)
    img[:, ::20] = 30
    img[:, 10::20] = 200
    return img


def test_sharp_image_passes_all_checks(tmp_path: Path) -> None:
    path = _write_jpeg(tmp_path / "sharp.jpg", _sharp_tread_like())
    report = check_image(path)
    assert report.flags == ()
    assert report.usable
    assert report.sharpness > BLURRY_LAPLACIAN_VAR


def test_blurry_image_flagged_but_still_usable(tmp_path: Path) -> None:
    """BLURRY is advisory, not blocking (D-034): the flag is raised but `usable`
    stays True so the measurement pipeline still runs on near-threshold shots."""
    sharp = _sharp_tread_like()
    blurred = cv2.GaussianBlur(sharp, (51, 51), 15)
    path = _write_jpeg(tmp_path / "blurry.jpg", blurred)
    report = check_image(path)
    codes = {f.code for f in report.flags}
    assert FlagCode.BLURRY in codes
    assert report.usable


def test_underexposed_image_flagged(tmp_path: Path) -> None:
    dark = np.full((1600, 1600, 3), 15, dtype=np.uint8)
    path = _write_jpeg(tmp_path / "dark.jpg", dark)
    report = check_image(path)
    codes = {f.code for f in report.flags}
    assert FlagCode.UNDEREXPOSED in codes


def test_overexposed_with_glare_flagged(tmp_path: Path) -> None:
    bright = np.full((1600, 1600, 3), 250, dtype=np.uint8)
    bright[100:300, 100:300] = 255  # a plateau at full saturation → glare
    path = _write_jpeg(tmp_path / "bright.jpg", bright)
    report = check_image(path)
    codes = {f.code for f in report.flags}
    assert FlagCode.OVEREXPOSED in codes or FlagCode.GLARE in codes


def test_low_resolution_flagged(tmp_path: Path) -> None:
    small = _sharp_tread_like(size=MIN_SHORT_SIDE_PX - 100)
    path = _write_jpeg(tmp_path / "tiny.jpg", small)
    report = check_image(path)
    codes = {f.code for f in report.flags}
    assert FlagCode.LOW_RESOLUTION in codes


def test_corrupt_bytes_raise_input_quality_error(tmp_path: Path) -> None:
    path = tmp_path / "corrupt.jpg"
    path.write_bytes(b"not an image")
    with pytest.raises(InputQualityError):
        check_image(path)


def test_report_rounds_metrics_for_stable_logging(tmp_path: Path) -> None:
    path = _write_jpeg(tmp_path / "sharp.jpg", _sharp_tread_like())
    report = check_image(path)
    # Spot check: rounded to 1 decimal.
    assert report.sharpness == round(report.sharpness, 1)
    assert report.mean_luma == round(report.mean_luma, 1)
