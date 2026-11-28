"""Tests for stage-2 coin detector in rodi.tread.coin against synthetic fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import cv2
import numpy as np
import pytest

from rodi.tread.coin import detect_coins
from tests.fixtures.tread.synth import CoinOnWhiteSpec, generate_coin_on_white

FIXTURES = Path(__file__).parent.parent / "fixtures" / "tread"
COIN_ON_WHITE = sorted(FIXTURES.glob("coin_on_white_*.png"))


@pytest.mark.parametrize("png_path", COIN_ON_WHITE, ids=lambda p: p.stem)
def test_detects_single_coin_within_tolerance(png_path: Path) -> None:
    bgr = cv2.imread(str(png_path))
    assert bgr is not None, f"fixture missing: {png_path}"
    truth = json.loads(png_path.with_suffix(".truth.json").read_text(encoding="utf-8"))

    detections = detect_coins(bgr)

    assert len(detections) == 1, f"expected exactly 1 detection, got {len(detections)}"
    det = detections[0]
    e = det.ellipse

    assert abs(e.cx_px - truth["cx_px"]) <= 2.0, f"cx off: {e.cx_px} vs {truth['cx_px']}"
    assert abs(e.cy_px - truth["cy_px"]) <= 2.0, f"cy off: {e.cy_px} vs {truth['cy_px']}"
    assert abs(e.a_px - truth["a_px"]) / truth["a_px"] <= 0.05, f"a_px off: {e.a_px} vs {truth['a_px']}"
    assert abs(e.b_px - truth["b_px"]) / truth["b_px"] <= 0.05, f"b_px off: {e.b_px} vs {truth['b_px']}"
    assert e.aspect_ratio >= 0.75
    assert det.fit_residual_px > 0.0
    assert det.groove_idx is None


def test_blank_image_returns_no_detections() -> None:
    blank = np.full((800, 800, 3), 255, dtype=np.uint8)
    assert detect_coins(blank) == []


def test_empty_array_returns_no_detections() -> None:
    assert detect_coins(np.zeros((0, 0, 3), dtype=np.uint8)) == []


def test_two_coins_detected_both_within_tolerance() -> None:
    """Two non-overlapping coins → exactly 2 detections, each near its ground truth."""
    spec_a = CoinOnWhiteSpec(
        seed=11, size_px=600, coin_cx=180, coin_cy=200, coin_a_px=70, coin_b_px=55, theta_rad=0.0
    )
    spec_b = CoinOnWhiteSpec(
        seed=12, size_px=600, coin_cx=430, coin_cy=380, coin_a_px=90, coin_b_px=72, theta_rad=0.0
    )
    img_a = generate_coin_on_white(spec_a)
    img_b = generate_coin_on_white(spec_b)
    combined = np.minimum(img_a, img_b)  # white background preserved, coins kept dark

    detections = detect_coins(combined)
    assert len(detections) == 2

    centres = sorted((d.ellipse.cx_px, d.ellipse.cy_px, d.ellipse.a_px) for d in detections)
    truths = sorted([(180.0, 200.0, 70.0), (430.0, 380.0, 90.0)])
    for det_centre, truth_centre in zip(centres, truths, strict=True):
        assert abs(det_centre[0] - truth_centre[0]) <= 2.0
        assert abs(det_centre[1] - truth_centre[1]) <= 2.0
        assert abs(det_centre[2] - truth_centre[2]) / truth_centre[2] <= 0.05


def test_sort_order_larger_coin_first() -> None:
    """When two coins of different sizes are present, the larger one ranks first."""
    small = CoinOnWhiteSpec(
        seed=21, size_px=600, coin_cx=170, coin_cy=180, coin_a_px=50, coin_b_px=40, theta_rad=0.0
    )
    large = CoinOnWhiteSpec(
        seed=22, size_px=600, coin_cx=430, coin_cy=400, coin_a_px=110, coin_b_px=88, theta_rad=0.0
    )
    combined = np.minimum(generate_coin_on_white(small), generate_coin_on_white(large))

    detections = detect_coins(combined)
    assert len(detections) == 2
    assert detections[0].ellipse.a_px > detections[1].ellipse.a_px
