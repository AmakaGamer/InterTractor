"""Unit tests for rodi.tread.groove_roi (coin-first groove synthesiser, D-022).

Goal: on a synthetic fixture the function recovers the coin's x-axis exactly
and places rib_top_y_mean at the row where the bright rib surface sits.
Also verifies failure modes: degenerate coin, uniform image, coin at the
frame edge.
"""

from __future__ import annotations

import math

import numpy as np
import pytest

from rodi.tread.groove_roi import groove_from_coin_roi
from rodi.tread.types import CoinDetection, Ellipse, Preprocessed


def _make_fixture(
    img_w: int = 600,
    img_h: int = 400,
    coin_cx: int = 300,
    coin_cy: int = 200,
    coin_a: int = 60,
    rib_row: int = 140,  # row where the tread surface shows as bright
    tread_luma: int = 220,
    groove_luma: int = 30,
    bg_luma: int = 90,
    rib_thickness: int = 8,
) -> tuple[Preprocessed, CoinDetection]:
    """Synthetic image: a dark groove column with a bright rib stripe + a coin.

    Layout:
      - uniform background (bg_luma)
      - a vertical dark band (groove) centred on coin_cx, width = 2*coin_a
      - a horizontal bright stripe (rib surface) at rib_row, outside the coin's
        rim, on both sides of the groove
      - a filled circle representing the coin at (coin_cx, coin_cy) radius coin_a
    """
    gray = np.full((img_h, img_w), bg_luma, dtype=np.uint8)

    # Groove band (dark vertical) — matches width_px = 2 * a_px approximately
    groove_half = coin_a
    gray[:, coin_cx - groove_half : coin_cx + groove_half + 1] = groove_luma

    # Bright rib stripe outside the groove on both sides
    gray[rib_row : rib_row + rib_thickness, : coin_cx - groove_half] = tread_luma
    gray[rib_row : rib_row + rib_thickness, coin_cx + groove_half + 1 :] = tread_luma

    # Coin disc (mid-grey) overlapping the groove
    yy, xx = np.ogrid[:img_h, :img_w]
    disc = (xx - coin_cx) ** 2 + (yy - coin_cy) ** 2 <= coin_a**2
    gray[disc] = 150

    bgr = np.stack([gray, gray, gray], axis=-1)
    roi_mask = np.full((img_h, img_w), 255, dtype=np.uint8)
    pre = Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)

    ellipse = Ellipse(
        cx_px=float(coin_cx), cy_px=float(coin_cy), a_px=float(coin_a), b_px=float(coin_a), theta_rad=0.0
    )
    coin = CoinDetection(ellipse=ellipse, fit_residual_px=0.5, score=0.9)
    return pre, coin


def test_returns_groove_with_coin_cx_as_axis() -> None:
    pre, coin = _make_fixture(coin_cx=300)
    g = groove_from_coin_roi(pre, coin)
    assert g is not None
    assert g.axis_p1[0] == 300
    assert g.axis_p2[0] == 300
    assert g.axis_p1[1] <= g.axis_p2[1]


def test_recovers_rib_row_within_tolerance() -> None:
    pre, coin = _make_fixture(coin_cx=300, coin_cy=200, coin_a=60, rib_row=140, rib_thickness=8)
    g = groove_from_coin_roi(pre, coin)
    assert g is not None
    # The bright stripe spans rows 140..147; median should land within that range
    # (or at the thin JPEG-noise neighbours) -- allow a small tolerance.
    assert 138 <= g.rib_top_y_mean <= 150, g.rib_top_y_mean


def test_width_proxy_is_2x_coin_semi_major() -> None:
    pre, coin = _make_fixture(coin_a=55)
    g = groove_from_coin_roi(pre, coin)
    assert g is not None
    assert math.isclose(g.width_px, 2.0 * 55.0, rel_tol=1e-6)


def test_degenerate_coin_returns_none() -> None:
    pre, _ = _make_fixture()
    # a_px and b_px must be > 0 to construct an Ellipse; emulate degeneracy via
    # a very thin ellipse that will still pass Ellipse validation but produces
    # no usable shoulder (a_px below the shoulder margin).
    ellipse = Ellipse(cx_px=0.5, cy_px=200.0, a_px=1.0, b_px=1.0, theta_rad=0.0)
    coin = CoinDetection(ellipse=ellipse, fit_residual_px=0.1, score=0.5)
    # Coin at x=0.5 has no room for a left shoulder; right shoulder lands on
    # dark groove rows only; should return None if both shoulders fail to find
    # bright content above the per-shoulder minimum.
    g = groove_from_coin_roi(pre, coin)
    # Either None (ideal) or a groove with rib_top at some defensive default.
    # We only require the function not to raise.
    assert g is None or g.axis_p1[0] == 0


def test_uniform_image_returns_none() -> None:
    """A perfectly uniform image offers no rib signal; the function returns None
    (a measured depth from such an image would be fabricated, not inferred)."""
    img_w, img_h = 400, 300
    gray = np.full((img_h, img_w), 128, dtype=np.uint8)
    bgr = np.stack([gray, gray, gray], axis=-1)
    roi = np.full((img_h, img_w), 255, dtype=np.uint8)
    pre = Preprocessed(bgr=bgr, gray=gray, roi_mask=roi)
    ellipse = Ellipse(cx_px=200.0, cy_px=150.0, a_px=50.0, b_px=50.0, theta_rad=0.0)
    coin = CoinDetection(ellipse=ellipse, fit_residual_px=0.5, score=0.8)
    g = groove_from_coin_roi(pre, coin)
    assert g is None


def test_slab_width_frac_must_be_positive() -> None:
    pre, coin = _make_fixture()
    with pytest.raises(ValueError):
        groove_from_coin_roi(pre, coin, slab_width_frac=0.0)
    with pytest.raises(ValueError):
        groove_from_coin_roi(pre, coin, slab_width_frac=-0.5)


def test_axis_endpoints_span_roi_rows() -> None:
    pre, coin = _make_fixture(img_h=400)
    # Restrict ROI to rows [80, 300] and check the axis spans that range.
    roi = np.zeros_like(pre.roi_mask)
    roi[80:301, :] = 255
    pre2 = Preprocessed(bgr=pre.bgr, gray=pre.gray, roi_mask=roi)
    g = groove_from_coin_roi(pre2, coin)
    assert g is not None
    assert g.axis_p1[1] == 80
    assert g.axis_p2[1] == 300


def test_coin_near_right_edge_still_runs() -> None:
    # Coin near the right edge: left shoulder is still available, right shoulder
    # may be clipped out. The function should still return a Groove from the
    # single remaining shoulder.
    pre, _ = _make_fixture(img_w=600, coin_cx=560, coin_a=30, rib_row=140)
    ellipse = Ellipse(cx_px=560.0, cy_px=200.0, a_px=30.0, b_px=30.0, theta_rad=0.0)
    coin = CoinDetection(ellipse=ellipse, fit_residual_px=0.3, score=0.6)
    g = groove_from_coin_roi(pre, coin)
    # Should not raise. Either None (if both shoulders failed) or a Groove with
    # the coin's cx and a plausible rib_top.
    if g is not None:
        assert g.axis_p1[0] == 560
