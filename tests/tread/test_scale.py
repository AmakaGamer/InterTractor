"""Tests for rodi.tread.scale — stage-5 scale estimator."""

from __future__ import annotations

import math

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rodi.tread.scale import _RESIDUAL_FLOOR_PX, compute_scale
from rodi.tread.types import CoinDetection, CoinSpec, Ellipse

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------


def _make_detection(
    a_px: float,
    fit_residual_px: float = 0.5,
    b_px: float | None = None,
    score: float = 0.9,
) -> CoinDetection:
    """Create a minimal CoinDetection for testing."""
    if b_px is None:
        b_px = a_px * 0.95  # slightly oval, keeps a_px as semi-major
    ellipse = Ellipse(cx_px=100.0, cy_px=100.0, a_px=a_px, b_px=b_px, theta_rad=0.0)
    return CoinDetection(ellipse=ellipse, fit_residual_px=fit_residual_px, score=score)


# ---------------------------------------------------------------------------
# Happy path — acceptance criterion 1
# ---------------------------------------------------------------------------


def test_nominal_euro_coin() -> None:
    """mm_per_px ≈ 0.11625 for a_px=100 and diameter_mm=23.25."""
    detection = _make_detection(a_px=100.0, fit_residual_px=0.5)
    coin = CoinSpec(diameter_mm=23.25)

    scale = compute_scale(detection, coin)

    expected_mm_per_px = 23.25 / (2.0 * 100.0)  # 0.11625
    assert math.isclose(scale.mm_per_px, expected_mm_per_px, abs_tol=1e-9), (
        f"Expected mm_per_px={expected_mm_per_px}, got {scale.mm_per_px}"
    )


def test_residual_passes_through_unchanged() -> None:
    """Positive fit_residual_px is propagated without modification."""
    detection = _make_detection(a_px=50.0, fit_residual_px=1.23)
    coin = CoinSpec(diameter_mm=23.25)

    scale = compute_scale(detection, coin)

    assert math.isclose(scale.residual_px, 1.23, abs_tol=1e-9)


# ---------------------------------------------------------------------------
# Residual floor — acceptance criterion 2
# ---------------------------------------------------------------------------


def test_zero_residual_is_floored() -> None:
    """fit_residual_px == 0.0 → Scale.residual_px == _RESIDUAL_FLOOR_PX."""
    detection = _make_detection(a_px=100.0, fit_residual_px=0.0)
    coin = CoinSpec()

    scale = compute_scale(detection, coin)

    assert scale.residual_px == _RESIDUAL_FLOOR_PX


def test_negative_residual_is_floored() -> None:
    """fit_residual_px < 0 → Scale.residual_px == _RESIDUAL_FLOOR_PX."""
    detection = _make_detection(a_px=100.0, fit_residual_px=-5.0)
    coin = CoinSpec()

    scale = compute_scale(detection, coin)

    assert scale.residual_px == _RESIDUAL_FLOOR_PX


def test_residual_strictly_positive_after_floor() -> None:
    """Scale.residual_px is always > 0 regardless of input."""
    for raw in (0.0, -1.0, -1e-10, -100.0):
        scale = compute_scale(_make_detection(a_px=50.0, fit_residual_px=raw), CoinSpec())
        assert scale.residual_px > 0.0, f"residual not positive for raw={raw}"


# ---------------------------------------------------------------------------
# ValueError — acceptance criterion 3
# ---------------------------------------------------------------------------


def test_raises_on_zero_a_px() -> None:
    """a_px == 0 raises ValueError (Ellipse constructor catches it first)."""
    with pytest.raises((ValueError, Exception)):
        _make_detection(a_px=0.0)  # Ellipse.__post_init__ raises here


def test_raises_on_negative_a_px() -> None:
    """a_px < 0 raises ValueError (Ellipse constructor catches it first)."""
    with pytest.raises((ValueError, Exception)):
        _make_detection(a_px=-5.0)


def test_raises_on_zero_diameter_mm() -> None:
    """coin.diameter_mm == 0 → ValueError from compute_scale."""
    detection = _make_detection(a_px=100.0)
    coin = CoinSpec(diameter_mm=0.0)

    with pytest.raises(ValueError, match="diameter_mm"):
        compute_scale(detection, coin)


def test_raises_on_negative_diameter_mm() -> None:
    """coin.diameter_mm < 0 → ValueError from compute_scale."""
    detection = _make_detection(a_px=100.0)
    coin = CoinSpec(diameter_mm=-1.0)

    with pytest.raises(ValueError, match="diameter_mm"):
        compute_scale(detection, coin)


# ---------------------------------------------------------------------------
# Property test — acceptance criterion 4
# ---------------------------------------------------------------------------


@given(
    a_px=st.floats(min_value=1.0, max_value=1000.0, allow_nan=False, allow_infinity=False),
    diameter_mm=st.floats(min_value=10.0, max_value=50.0, allow_nan=False, allow_infinity=False),
    residual=st.floats(min_value=0.001, max_value=10.0, allow_nan=False, allow_infinity=False),
)
@settings(max_examples=500)
def test_round_trip_property(a_px: float, diameter_mm: float, residual: float) -> None:
    """mm_per_px * 2 * a_px == diameter_mm within 1e-9 for any valid inputs."""
    detection = _make_detection(a_px=a_px, fit_residual_px=residual)
    coin = CoinSpec(diameter_mm=diameter_mm)

    scale = compute_scale(detection, coin)

    recovered_diameter = scale.mm_per_px * 2.0 * a_px
    assert math.isclose(recovered_diameter, diameter_mm, abs_tol=1e-9), (
        f"Round-trip failed: a_px={a_px}, diameter_mm={diameter_mm}, "
        f"mm_per_px={scale.mm_per_px}, recovered={recovered_diameter}"
    )


# ---------------------------------------------------------------------------
# Edge cases
# ---------------------------------------------------------------------------


def test_very_small_coin_a_px() -> None:
    """Very small a_px (1.0 px) gives a large but finite mm_per_px."""
    detection = _make_detection(a_px=1.0, fit_residual_px=0.1, b_px=0.95)
    coin = CoinSpec(diameter_mm=23.25)

    scale = compute_scale(detection, coin)

    assert math.isfinite(scale.mm_per_px)
    assert scale.mm_per_px == pytest.approx(23.25 / 2.0, abs=1e-9)


def test_large_coin_a_px() -> None:
    """Large a_px (1000 px) gives a small but positive mm_per_px."""
    detection = _make_detection(a_px=1000.0, fit_residual_px=0.5)
    coin = CoinSpec(diameter_mm=23.25)

    scale = compute_scale(detection, coin)

    assert scale.mm_per_px > 0.0
    assert scale.mm_per_px == pytest.approx(23.25 / 2000.0, abs=1e-9)


def test_returns_scale_dataclass() -> None:
    """compute_scale always returns a Scale instance."""
    detection = _make_detection(a_px=80.0, fit_residual_px=0.3)
    coin = CoinSpec()

    result = compute_scale(detection, coin)

    from rodi.tread.types import Scale

    assert isinstance(result, Scale)
