"""Tests for rodi.tread.preprocess (stage 1: decode + ROI)."""

from __future__ import annotations

from pathlib import Path

import cv2
import numpy as np
import pytest
from PIL import Image

from rodi.errors import InputQualityError
from rodi.tread.preprocess import preprocess
from rodi.tread.types import Preprocessed

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

_REAL_OVERVIEW = Path("data/own/tread/tyre1/tyre1_topdown_overview_v1.jpg")

# Minimum ROI coverage fraction required by the plan (stage 1 acceptance criterion).
_MIN_ROI_COVERAGE = 0.40


def _make_png(tmp_path: Path, height: int = 400, width: int = 600) -> Path:
    """Write a synthetic BGR image (grey gradient) as a PNG and return its path."""
    bgr = np.zeros((height, width, 3), dtype=np.uint8)
    # Fill with mid-grey so the dark-pixel mask finds something.
    bgr[:] = 80
    # Add a bright floor strip at the bottom to exercise the floor-exclusion path.
    bgr[300:, :] = 220
    p = tmp_path / "synth.png"
    cv2.imwrite(str(p), bgr)
    return p


def _make_exif_rotated_png(tmp_path: Path) -> tuple[Path, tuple[int, int]]:
    """Write a portrait PNG with EXIF orientation=6 (90° CW) and return (path, corrected_shape).

    Raw bytes are landscape (W=200, H=100); after EXIF correction the logical
    image is portrait (H=200, W=100).  Corrected shape tuple is (height, width).
    """
    # Build a 100x200 (HxW) landscape image in memory.
    raw_w, raw_h = 200, 100
    img = Image.fromarray(np.zeros((raw_h, raw_w, 3), dtype=np.uint8))

    # Encode EXIF orientation tag 6 = 90° CW (PIL's exif_transpose reverses it to portrait).
    exif_data = img.getexif()
    exif_data[0x0112] = 6  # Orientation tag
    p = tmp_path / "rotated.jpg"
    img.save(str(p), exif=exif_data.tobytes())

    # After exif_transpose: logical shape is (200, 100) i.e. portrait.
    corrected_shape = (raw_w, raw_h)  # (H=200, W=100)
    return p, corrected_shape


def _make_corrupt_file(tmp_path: Path) -> Path:
    """Write a file with invalid image bytes."""
    p = tmp_path / "corrupt.jpg"
    p.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 20 + b"not an image")
    return p


# ---------------------------------------------------------------------------
# Acceptance criteria tests
# ---------------------------------------------------------------------------


def test_returns_correct_shapes(tmp_path: Path) -> None:
    """AC-1: shapes and dtypes are correct on a synthetic 400x600 image."""
    path = _make_png(tmp_path, height=400, width=600)
    result = preprocess(path)

    assert isinstance(result, Preprocessed)
    assert result.bgr.shape == (400, 600, 3), f"bgr shape {result.bgr.shape}"
    assert result.gray.shape == (400, 600), f"gray shape {result.gray.shape}"
    assert result.roi_mask.shape == (400, 600), f"roi_mask shape {result.roi_mask.shape}"
    assert result.bgr.dtype == np.uint8
    assert result.gray.dtype == np.uint8
    assert result.roi_mask.dtype == np.uint8


def test_exif_rotation_applied(tmp_path: Path) -> None:
    """AC-2: EXIF orientation is applied; returned bgr has the corrected (H, W)."""
    path, (expected_h, expected_w) = _make_exif_rotated_png(tmp_path)
    result = preprocess(path)

    assert result.bgr.shape[0] == expected_h, f"expected H={expected_h}, got {result.bgr.shape[0]}"
    assert result.bgr.shape[1] == expected_w, f"expected W={expected_w}, got {result.bgr.shape[1]}"


def test_corrupt_bytes_raises_input_quality_error(tmp_path: Path) -> None:
    """AC-3: corrupt bytes raise InputQualityError, never a bare exception."""
    path = _make_corrupt_file(tmp_path)
    with pytest.raises(InputQualityError):
        preprocess(path)


def test_missing_file_raises_input_quality_error(tmp_path: Path) -> None:
    """Edge case: non-existent path raises InputQualityError."""
    with pytest.raises(InputQualityError):
        preprocess(tmp_path / "does_not_exist.jpg")


def test_roi_mask_has_nonzero_pixels(tmp_path: Path) -> None:
    """AC-4: ROI mask has at least one non-zero pixel on the synthetic image."""
    path = _make_png(tmp_path)
    result = preprocess(path)
    assert np.count_nonzero(result.roi_mask) > 0, "roi_mask is entirely zero"


def test_roi_mask_values_are_binary(tmp_path: Path) -> None:
    """ROI mask contains only 0 and 255 (uint8 binary mask)."""
    path = _make_png(tmp_path)
    result = preprocess(path)
    unique_vals = set(np.unique(result.roi_mask).tolist())
    assert unique_vals <= {0, 255}, f"unexpected mask values: {unique_vals}"


def test_all_arrays_share_spatial_dims(tmp_path: Path) -> None:
    """bgr, gray and roi_mask all have the same (H, W)."""
    path = _make_png(tmp_path, height=320, width=480)
    r = preprocess(path)
    assert r.bgr.shape[:2] == r.gray.shape == r.roi_mask.shape


@pytest.mark.skipif(
    not _REAL_OVERVIEW.exists(),
    reason=f"real fixture not present: {_REAL_OVERVIEW}",
)
def test_roi_coverage_on_real_overview() -> None:
    """AC-5 (slow/conditional): ROI mask covers >= 40% of the frame on the real overview photo."""
    result = preprocess(_REAL_OVERVIEW)
    coverage = float(np.count_nonzero(result.roi_mask)) / result.roi_mask.size
    assert coverage >= _MIN_ROI_COVERAGE, f"ROI coverage {coverage:.1%} < required {_MIN_ROI_COVERAGE:.0%}"
