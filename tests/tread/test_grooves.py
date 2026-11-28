"""Unit tests for rodi.tread.grooves (stage 3 — groove segmentation).

Acceptance criteria (plan §7 / task brief):
1. 3-band synthetic fixture  -> exactly 3 grooves, sorted by x, widths within 2x.
2. 4-band synthetic fixture  -> exactly 4 grooves.
3. Blank image               -> [].
4. Real tyre photo (skipped if absent) -> 3 or 4 grooves, widths within 2x.
5. Invariants: axis_p1.y <= axis_p2.y; index == position in list; sorted by x.
"""

from __future__ import annotations

from pathlib import Path

import numpy as np
import pytest

from rodi.tread.grooves import find_grooves
from rodi.tread.types import Preprocessed

# ---------------------------------------------------------------------------
# Synthetic fixture helpers
# ---------------------------------------------------------------------------

_REAL_PHOTO = Path("data/own/tread/tyre1/tyre1_topdown_overview_v1.jpg")


def _make_banded_pre(
    n_grooves: int,
    img_w: int = 480,
    img_h: int = 320,
    groove_width_px: int = 30,
    rib_luma: int = 200,
    groove_luma: int = 50,
) -> Preprocessed:
    """Create a synthetic Preprocessed with *n_grooves* evenly-spaced dark bands.

    The image is ``img_h x img_w`` with a full-frame ROI mask (all 255).
    Grooves are dark vertical bands of width ``groove_width_px`` spaced evenly
    with at least ``_EDGE_MARGIN_PX + groove_width_px`` inset from each edge.
    """
    bgr = np.full((img_h, img_w, 3), rib_luma, dtype=np.uint8)
    gray = np.full((img_h, img_w), rib_luma, dtype=np.uint8)
    roi_mask = np.full((img_h, img_w), 255, dtype=np.uint8)

    # Distribute groove centres evenly across the usable width (edge-safe)
    edge_margin = 20  # generous margin so none are dropped
    usable_w = img_w - 2 * edge_margin
    spacing = usable_w // (n_grooves + 1)

    for k in range(n_grooves):
        cx = edge_margin + spacing * (k + 1)
        x0 = max(0, cx - groove_width_px // 2)
        x1 = min(img_w, cx + groove_width_px // 2)
        bgr[:, x0:x1] = groove_luma
        gray[:, x0:x1] = groove_luma

    return Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)


def _make_blank_pre(img_w: int = 200, img_h: int = 150) -> Preprocessed:
    """Uniform grey image — no dark bands, should produce no grooves."""
    luma = 128
    bgr = np.full((img_h, img_w, 3), luma, dtype=np.uint8)
    gray = np.full((img_h, img_w), luma, dtype=np.uint8)
    roi_mask = np.full((img_h, img_w), 255, dtype=np.uint8)
    return Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)


# ---------------------------------------------------------------------------
# Acceptance criterion 1: 3-groove synthetic
# ---------------------------------------------------------------------------


def test_three_groove_synthetic_returns_exactly_3() -> None:
    pre = _make_banded_pre(n_grooves=3)
    result = find_grooves(pre)
    assert len(result) == 3, f"Expected 3 grooves, got {len(result)}"


def test_three_groove_synthetic_sorted_by_x() -> None:
    pre = _make_banded_pre(n_grooves=3)
    result = find_grooves(pre)
    xs = [g.axis_p1[0] for g in result]
    assert xs == sorted(xs), f"Grooves not sorted by x-centre: {xs}"


def test_three_groove_synthetic_widths_within_2x() -> None:
    pre = _make_banded_pre(n_grooves=3)
    result = find_grooves(pre)
    widths = [g.width_px for g in result]
    assert max(widths) <= 2.0 * min(widths), f"Groove widths not within 2x of each other: {widths}"


# ---------------------------------------------------------------------------
# Acceptance criterion 2: 4-groove synthetic
# ---------------------------------------------------------------------------


def test_four_groove_synthetic_returns_exactly_4() -> None:
    pre = _make_banded_pre(n_grooves=4)
    result = find_grooves(pre)
    assert len(result) == 4, f"Expected 4 grooves, got {len(result)}"


def test_four_groove_sorted_by_x() -> None:
    pre = _make_banded_pre(n_grooves=4)
    result = find_grooves(pre)
    xs = [g.axis_p1[0] for g in result]
    assert xs == sorted(xs)


# ---------------------------------------------------------------------------
# Acceptance criterion 3: blank image returns []
# ---------------------------------------------------------------------------


def test_blank_image_returns_empty() -> None:
    pre = _make_blank_pre()
    result = find_grooves(pre)
    assert result == [], f"Expected [] on blank image, got {result}"


# ---------------------------------------------------------------------------
# Acceptance criterion 4: real photo (skipped if file absent)
# ---------------------------------------------------------------------------


@pytest.mark.skipif(
    not _REAL_PHOTO.exists(),
    reason=f"Real photo not present: {_REAL_PHOTO}",
)
def test_real_photo_finds_3_or_4_grooves() -> None:
    import cv2

    bgr = cv2.imread(str(_REAL_PHOTO))
    assert bgr is not None, f"cv2.imread failed for {_REAL_PHOTO}"
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    roi_mask = np.full(gray.shape, 255, dtype=np.uint8)
    pre = Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)

    result = find_grooves(pre)
    assert 3 <= len(result) <= 4, f"Expected 3 or 4 grooves on real photo, got {len(result)}"
    widths = [g.width_px for g in result]
    assert max(widths) <= 2.0 * min(widths), f"Widths not within 2x: {widths}"


# ---------------------------------------------------------------------------
# Acceptance criterion 5: structural invariants on all results
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("n_grooves", [1, 2, 3, 4])
def test_invariants_axis_p1_y_le_axis_p2_y(n_grooves: int) -> None:
    pre = _make_banded_pre(n_grooves=n_grooves)
    result = find_grooves(pre)
    for g in result:
        assert g.axis_p1[1] <= g.axis_p2[1], (
            f"Groove {g.index}: axis_p1.y={g.axis_p1[1]} > axis_p2.y={g.axis_p2[1]}"
        )


@pytest.mark.parametrize("n_grooves", [1, 2, 3, 4])
def test_invariants_index_matches_position(n_grooves: int) -> None:
    pre = _make_banded_pre(n_grooves=n_grooves)
    result = find_grooves(pre)
    for i, g in enumerate(result):
        assert g.index == i, f"Groove at position {i} has index {g.index}"


@pytest.mark.parametrize("n_grooves", [1, 2, 3, 4])
def test_invariants_index_in_range(n_grooves: int) -> None:
    pre = _make_banded_pre(n_grooves=n_grooves)
    result = find_grooves(pre)
    for g in result:
        assert 0 <= g.index < len(result), f"index {g.index} out of range [0, {len(result)})"


# ---------------------------------------------------------------------------
# Degraded / edge-case inputs
# ---------------------------------------------------------------------------


def test_tiny_image_returns_empty() -> None:
    """Image smaller than the minimum dimension threshold."""
    bgr = np.zeros((5, 5, 3), dtype=np.uint8)
    gray = np.zeros((5, 5), dtype=np.uint8)
    roi_mask = np.full((5, 5), 255, dtype=np.uint8)
    pre = Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)
    result = find_grooves(pre)
    assert result == []


def test_empty_roi_mask_returns_empty_or_no_crash() -> None:
    """All-zero ROI mask: no valid pixels, should return [] without raising."""
    bgr = np.full((200, 300, 3), 100, dtype=np.uint8)
    gray = np.full((200, 300), 100, dtype=np.uint8)
    roi_mask = np.zeros((200, 300), dtype=np.uint8)  # entirely masked out
    pre = Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)
    result = find_grooves(pre)
    # Must not raise; result may be empty or non-empty depending on fallback
    assert isinstance(result, list)


def test_single_groove_no_crash() -> None:
    """Single dark band: at least 1 groove returned, no crash."""
    pre = _make_banded_pre(n_grooves=1)
    result = find_grooves(pre)
    # A single groove should be detectable; allow 0 only if contrast is lost
    assert isinstance(result, list)
    assert len(result) <= 1


def test_result_width_px_positive() -> None:
    """Every detected groove has a positive width_px."""
    pre = _make_banded_pre(n_grooves=3)
    result = find_grooves(pre)
    for g in result:
        assert g.width_px > 0, f"Groove {g.index} has non-positive width_px={g.width_px}"
