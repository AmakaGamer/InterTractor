"""Coin-first groove-ROI synthesiser for the L3 tread-depth pipeline.

The capture protocol places a 1-euro coin edge-down **inside one groove** of the
tyre. The coin detector is reliable (17/17 on real phone photos, D-032), so the
coin's x-centre is the most trustworthy anchor for "where the groove is". This
module turns one :class:`CoinDetection` into a synthetic :class:`Groove` that
downstream stages (``compute_scale``, ``estimate_depth``) can consume as-is.

Why this exists
---------------
The purely-luminance groove detector (:mod:`rodi.tread.grooves`) often returns
spurious image-edge bands and sometimes misses the real groove the coin sits
in, so the end-to-end pipeline measured only 1/17 photos and that one returned
depth=0.0 mm (false "groove" matched with a hand/skin circle, see D-033).

Approach
--------
1. Define a vertical **slab** around the coin's x-centre: columns in
   ``[cx - slab_width_frac * a_px, cx + slab_width_frac * a_px]`` (clipped).
2. **Shoulder columns** are the slab's extreme columns (just outside the coin's
   horizontal footprint ``[cx - a_px, cx + a_px]``). The rib (tread) surface
   shows as bright pixels in those shoulder columns at roughly the coin's
   vertical position.
3. Estimate ``rib_top_y_mean`` with the same brightness heuristic used by the
   global detector (median y of the top ``RIB_BRIGHT_PCT`` brightest rows in a
   vertical window around the coin), restricted to rows inside the ROI mask.
4. Groove width is approximated as ``2 * a_px`` -- the coin is embedded in the
   groove, so the groove is at least as wide as the coin's diameter.

This path is pure and deterministic (no I/O, no random state). Returns
``None`` when the coin is too close to the frame edge for a two-sided shoulder
window to exist, or when both shoulders fall entirely outside the ROI.

Public API
----------
``groove_from_coin_roi(pre, coin, *, slab_width_frac=1.5) -> Groove | None``
"""

from __future__ import annotations

import logging
from typing import Final

import numpy as np

from rodi.tread.types import CoinDetection, Groove, Preprocessed

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants (seed values; tune against data/own/tread once labels exist)
# ---------------------------------------------------------------------------

# Default half-width of the slab around the coin's cx, in units of a_px.
# Total slab width = 2 * slab_width_frac * a_px. At 1.5 a 220-px coin gets a
# ~660-px slab -- wide enough to always include the shoulder columns even for
# a moderately-tilted phone shot.
_DEFAULT_SLAB_WIDTH_FRAC: Final[float] = 1.5

# Shoulder offset (pixels beyond the coin's horizontal rim) where we start the
# "tread surface" sampling column. Small enough to stay on the same groove side,
# large enough to avoid the rim's own bright glint.
_SHOULDER_MARGIN_PX: Final[int] = 8

# Shoulder column thickness: average over this many columns on each side to
# denoise against local JPEG texture without washing out tread edges.
_SHOULDER_THICKNESS_PX: Final[int] = 12

# Vertical window around the coin's cy, in units of b_px, inside which we
# search for the rib-top brightness band. 1.8 * b covers the coin plus a
# half-radius of context above and below so the rib surface is included even
# when the camera is tilted.
_RIB_VSEARCH_FRAC_B: Final[float] = 1.8

# Minimum number of valid (ROI-masked) rows per shoulder needed to trust the
# rib-surface estimate. Below this the shoulder is dropped; if both shoulders
# drop -> None.
_MIN_SHOULDER_ROWS: Final[int] = 8

# Bright-threshold fraction: a row is "rib-bright" when its mean luminance is
# within ``_RIB_BRIGHT_FRAC`` of the shoulder's max (scale-invariant, so a
# dark-rubber tyre and a sunlit tyre both work). 0.5 means "at least halfway
# from the darkest to the brightest row mean" -- tight enough to exclude mid-
# luminance tread background, loose enough to catch the rib even if JPEG
# compression wobbles the local brightness.
_RIB_BRIGHT_FRAC: Final[float] = 0.5

# Minimum brightness dynamic range (0-255) across the shoulder's row means for
# the rib signal to be considered present. Uniform images -> None.
_MIN_DYN_RANGE: Final[float] = 2.0

# Groove width proxy: coin is embedded in the groove, so groove_width_px ~=
# COIN_WIDTH_FACTOR * a_px. 2.0 is the geometric minimum (coin diameter);
# slightly more allows for the groove walls flaring at the top.
_COIN_WIDTH_FACTOR: Final[float] = 2.0


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _shoulder_rib_top_y(
    gray: np.ndarray,
    roi_mask: np.ndarray,
    col_start: int,
    col_end: int,
    row_top: int,
    row_bottom: int,
) -> float | None:
    """Return the topmost bright row (rib-surface leading edge) in a shoulder band.

    Approach: compute per-row mean luminance over the shoulder band restricted
    to the ROI; discard rows with no ROI pixels; threshold at the
    ``_RIB_BRIGHT_PCT``-th percentile of the per-row means; return the smallest
    row index (topmost y) that passes.

    Rationale: in a near-top-down tread photo the rib surface appears as a
    bright horizontal band in the shoulder columns, extending downward to the
    frame edge. The *top* of that band is the row where the rib begins -- the
    anchor the depth formula wants (``band_px = rib_top_y - coin_top_y``).
    Taking the median of all bright rows pulls below the rib leading edge when
    the bright area is tall (false deepening); taking the topmost row stays
    at the rib leading edge regardless of band height.

    Returns ``None`` when fewer than ``_MIN_SHOULDER_ROWS`` valid rows are
    available or the brightness dynamic range is below ``_MIN_DYN_RANGE``
    (uniform image, no rib signal).
    """
    h, w = gray.shape
    col_start = max(0, col_start)
    col_end = min(w, col_end)
    row_top = max(0, row_top)
    row_bottom = min(h - 1, row_bottom)
    if col_end <= col_start or row_bottom <= row_top:
        return None

    band = gray[row_top : row_bottom + 1, col_start:col_end].astype(np.float64)
    mask_band = roi_mask[row_top : row_bottom + 1, col_start:col_end] > 0

    valid_per_row = mask_band.sum(axis=1)
    row_sum = (band * mask_band).sum(axis=1)
    valid_rows = valid_per_row > 0
    if valid_rows.sum() < _MIN_SHOULDER_ROWS:
        return None

    row_mean = np.zeros(band.shape[0], dtype=np.float64)
    row_mean[valid_rows] = row_sum[valid_rows] / valid_per_row[valid_rows]

    valid_values = row_mean[valid_rows]
    v_min = float(np.min(valid_values))
    v_max = float(np.max(valid_values))
    if v_max - v_min < _MIN_DYN_RANGE:
        return None

    threshold = v_min + _RIB_BRIGHT_FRAC * (v_max - v_min)
    bright = (row_mean >= threshold) & valid_rows
    bright_idx = np.where(bright)[0]
    if bright_idx.size == 0:
        return None
    return float(bright_idx[0] + row_top)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def groove_from_coin_roi(
    pre: Preprocessed,
    coin: CoinDetection,
    *,
    slab_width_frac: float = _DEFAULT_SLAB_WIDTH_FRAC,
) -> Groove | None:
    """Build the single :class:`Groove` that the given coin sits inside.

    The coin's x-centre is treated as the groove axis (ground truth from the
    capture protocol). The rib-top row is estimated from bright pixels on the
    shoulder columns just outside the coin's horizontal footprint, inside the
    ROI mask.

    Parameters
    ----------
    pre:
        Preprocessed image (:class:`Preprocessed`). ``gray`` is used for
        brightness; ``roi_mask`` gates the sample region.
    coin:
        A detected coin candidate (see :func:`rodi.tread.coin.detect_coins`).
        Its ``ellipse.cx_px`` is used as the groove x-axis and
        ``ellipse.a_px`` sets the slab width.
    slab_width_frac:
        Half-width of the slab around ``cx`` expressed in units of ``a_px``
        (default 1.5, so slab total width = 3 * a_px).

    Returns
    -------
    Groove | None
        A :class:`Groove` with ``axis_p1 = (cx, y_top)``, ``axis_p2 = (cx,
        y_bottom)`` (vertical axis spanning the ROI rows), ``width_px =
        2 * a_px``, and ``rib_top_y_mean`` from the shoulder median.
        ``None`` when the shoulder columns cannot be sampled (coin too close
        to a frame edge, or both shoulders fall outside the ROI).

    Never raises on valid inputs.
    """
    if slab_width_frac <= 0:
        raise ValueError(f"slab_width_frac must be positive; got {slab_width_frac!r}")

    gray = pre.gray
    roi_mask = pre.roi_mask
    h, w = gray.shape

    cx = round(coin.ellipse.cx_px)
    cy = round(coin.ellipse.cy_px)
    a_px = float(coin.ellipse.a_px)
    b_px = float(coin.ellipse.b_px)

    if a_px <= 0 or b_px <= 0:
        logger.debug("groove_from_coin_roi: degenerate coin a=%.2f b=%.2f", a_px, b_px)
        return None

    # Slab bounds (in image coordinates), clipped.
    slab_half = round(slab_width_frac * a_px)
    slab_left = max(0, cx - slab_half)
    slab_right = min(w, cx + slab_half + 1)

    # Shoulder column ranges: just outside the coin's horizontal rim.
    coin_left_edge = round(cx - a_px)
    coin_right_edge = round(cx + a_px)

    left_col_end = max(slab_left, coin_left_edge - _SHOULDER_MARGIN_PX)
    left_col_start = max(slab_left, left_col_end - _SHOULDER_THICKNESS_PX)

    right_col_start = min(slab_right, coin_right_edge + _SHOULDER_MARGIN_PX)
    right_col_end = min(slab_right, right_col_start + _SHOULDER_THICKNESS_PX)

    # Vertical window around the coin's cy for the brightness search.
    v_search = round(_RIB_VSEARCH_FRAC_B * b_px)
    row_top = max(0, cy - v_search)
    row_bottom = min(h - 1, cy + v_search)

    left_y = _shoulder_rib_top_y(gray, roi_mask, left_col_start, left_col_end, row_top, row_bottom)
    right_y = _shoulder_rib_top_y(gray, roi_mask, right_col_start, right_col_end, row_top, row_bottom)

    candidates = [y for y in (left_y, right_y) if y is not None]
    if not candidates:
        logger.debug(
            "groove_from_coin_roi: no bright shoulder stripe at cx=%d (left=%d,%d right=%d,%d)",
            cx,
            left_col_start,
            left_col_end,
            right_col_start,
            right_col_end,
        )
        return None

    # Mean of the two shoulders (more stable than max/min to one-side noise).
    rib_top_y_mean = float(np.mean(candidates))

    # Axis endpoints: span the ROI rows (fallback to full image if ROI empty).
    roi_rows_global = np.where(roi_mask.max(axis=1) > 0)[0]
    if roi_rows_global.size > 0:
        y_top = int(roi_rows_global[0])
        y_bottom = int(roi_rows_global[-1])
    else:
        y_top, y_bottom = 0, h - 1

    width_px = _COIN_WIDTH_FACTOR * a_px

    logger.debug(
        "groove_from_coin_roi: cx=%d a=%.1f rib_y=%.1f width=%.1f shoulders=%d",
        cx,
        a_px,
        rib_top_y_mean,
        width_px,
        len(candidates),
    )

    return Groove(
        index=0,
        axis_p1=(cx, y_top),
        axis_p2=(cx, y_bottom),
        width_px=width_px,
        rib_top_y_mean=rib_top_y_mean,
    )
