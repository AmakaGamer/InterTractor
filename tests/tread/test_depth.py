"""Tests for stage-6 depth estimator in rodi.tread.depth."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from rodi.contracts import MAX_PLAUSIBLE_DEPTH_MM, FlagCode
from rodi.tread.depth import estimate_depth
from rodi.tread.types import CoinDetection, CoinSpec, Ellipse

FIXTURES = Path(__file__).parent.parent / "fixtures" / "tread"
GROOVE_PNGS = sorted(FIXTURES.glob("coin_in_groove_depth_*.png"))


def _detection_from_truth(truth: dict[str, float]) -> CoinDetection:
    ellipse = Ellipse(
        cx_px=float(truth["coin_cx"]),
        cy_px=float(truth["coin_cy"]),
        a_px=float(truth["coin_a_px"]),
        b_px=float(truth["coin_b_px"]),
        theta_rad=0.0,
    )
    return CoinDetection(ellipse=ellipse, fit_residual_px=0.5, score=1.0)


@pytest.mark.parametrize("png_path", GROOVE_PNGS, ids=lambda p: p.stem)
def test_depth_within_tolerance_on_fixtures(png_path: Path) -> None:
    truth = json.loads(png_path.with_suffix(".truth.json").read_text(encoding="utf-8"))
    coin = _detection_from_truth(truth)

    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=float(truth["mm_per_px"]))

    expected = float(truth["groove_depth_mm"])
    rim = CoinSpec().rim_mm
    if expected <= rim:
        # Measurable range of the visible-band method.
        assert abs(est.depth_mm - expected) <= 0.8, f"depth {est.depth_mm} vs {expected}"
    else:
        # Beyond rim_mm the method physically saturates (coin fully inside groove,
        # band_mm=0 → depth=rim_mm). A single coin cannot resolve deeper grooves;
        # multi-coin or a taller reference is needed (plan §9, M3+ territory).
        assert est.depth_mm == pytest.approx(rim), f"expected saturation at rim={rim}, got {est.depth_mm}"
    assert est.u_mm > 0.0


def test_depth_is_non_decreasing_as_coin_moves_down_into_groove() -> None:
    """Coin moving down (larger coin_cy) → smaller visible band → larger depth."""
    mm_per_px = 0.08
    a, b = 145.0, 24.0
    depths: list[float] = []
    for coin_cy in [-10.0, -5.0, 0.0, 5.0, 10.0]:
        coin = CoinDetection(
            ellipse=Ellipse(cx_px=200.0, cy_px=coin_cy, a_px=a, b_px=b, theta_rad=0.0),
            fit_residual_px=0.5,
            score=1.0,
        )
        est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=mm_per_px)
        depths.append(est.depth_mm)
    assert depths == sorted(depths), f"not non-decreasing: {depths}"


def test_coin_fully_above_rib_gives_full_rim_depth() -> None:
    """band_mm=0 means no rim visible to subtract → depth equals rim height."""
    coin = CoinDetection(
        ellipse=Ellipse(cx_px=200.0, cy_px=100.0, a_px=145.0, b_px=24.0, theta_rad=0.0),
        fit_residual_px=0.5,
        score=1.0,
    )
    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=0.08)
    assert est.depth_mm == pytest.approx(CoinSpec().rim_mm)
    assert est.depth_mm >= 0.0


def test_invalid_mm_per_px_returns_clamped_flag() -> None:
    coin = CoinDetection(
        ellipse=Ellipse(cx_px=200.0, cy_px=0.0, a_px=145.0, b_px=24.0, theta_rad=0.0),
        fit_residual_px=0.5,
        score=1.0,
    )
    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=0.0)
    assert est.depth_mm == 0.0
    codes = {f.code for f in est.flags}
    assert FlagCode.VALUE_CLAMPED in codes


def test_overdeep_raw_estimate_is_clamped_to_contract_range() -> None:
    """A huge visible band → raw depth very negative → clamped to 0, VALUE_CLAMPED raised."""
    coin = CoinDetection(
        ellipse=Ellipse(cx_px=200.0, cy_px=-500.0, a_px=145.0, b_px=24.0, theta_rad=0.0),
        fit_residual_px=0.5,
        score=1.0,
    )
    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=0.08)
    assert 0.0 <= est.depth_mm <= MAX_PLAUSIBLE_DEPTH_MM
    codes = {f.code for f in est.flags}
    assert FlagCode.VALUE_CLAMPED in codes


def test_near_top_down_coin_with_negative_band_surfaces_tilt_hint() -> None:
    """Near-circular coin (aspect >= 0.95) + rib above coin top → actionable tilt message."""
    # aspect = b/a = 140/145 ≈ 0.966 (near-top-down), coin top at y=10 (cy=150, b=140)
    coin = CoinDetection(
        ellipse=Ellipse(cx_px=200.0, cy_px=150.0, a_px=145.0, b_px=140.0, theta_rad=0.0),
        fit_residual_px=0.5,
        score=1.0,
    )
    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=0.08)
    # band_px_signed = 0 - 10 = -10 < 0 → extra flag with tilt hint
    tilt_flags = [f for f in est.flags if f.code is FlagCode.VALUE_CLAMPED and "tilt phone" in f.message]
    assert tilt_flags, (
        f"expected a tilt-hint VALUE_CLAMPED flag; got {[(f.code, f.message) for f in est.flags]}"
    )
    assert "near-top-down" in tilt_flags[0].message


def test_oblique_coin_with_negative_band_flags_without_tilt_hint() -> None:
    """Non-circular coin (aspect < 0.95) + rib above coin top → generic clamp flag, no tilt hint."""
    # aspect = 24/145 ≈ 0.17 (very oblique) — not a top-down shot, geometry just happens to be off.
    coin = CoinDetection(
        ellipse=Ellipse(cx_px=200.0, cy_px=100.0, a_px=145.0, b_px=24.0, theta_rad=0.0),
        fit_residual_px=0.5,
        score=1.0,
    )
    est = estimate_depth(coin, rib_top_y_px=0.0, mm_per_px=0.08)
    clamp_flags = [f for f in est.flags if f.code is FlagCode.VALUE_CLAMPED and "band negative" in f.message]
    assert clamp_flags, "expected a band-negative VALUE_CLAMPED flag"
    assert "tilt phone" not in clamp_flags[0].message
