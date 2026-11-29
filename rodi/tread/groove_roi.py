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

import cv2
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

# Shoulder offset expressed as a fraction of the coin's semi-axis ``a_px``.
# Scales with coin size so the sampled columns sit at the same physical distance
# from the coin's rim across phone shots that vary from a=184 to a=414 px. A
# fixed 8-px offset let the coin's rim shadow/glint bleed into the shoulder band
# on 3 of 6 labelled zones, producing a spurious early rib-top detection and a
# 2-6 mm over-estimate of depth; ``0.30 * a_px`` moved the sampling columns
# clear of that shadow and brought the labelled face-on MAE from 2.3 mm to
# 0.9 mm (grid-searched on tyre1+tyre2 coin shots, 2026-11-29).
_SHOULDER_MARGIN_FRAC_A: Final[float] = 0.30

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

# Gradient-based rib detection: half-window for the finite-difference step. The
# "rib top" presents as a sharp sidewall->tread brightness jump; `row_mean[y+K] -
# row_mean[y-K]` with K ~= 1/60 of the search window captures it without being
# fooled by local JPEG texture. Tuned on our 6 labelled photos (0.0311-0.0698
# mm/px, search windows 740-1700 rows).
_GRADIENT_HALF_WINDOW_PX: Final[int] = 12

# Minimum peak gradient (brightness-per-step) to trust the gradient locator.
# Below this the signal is weak (flat sidewall or blur) and we fall back to the
# shoulder-median algorithm. ~20 DN step on a 0-255 scale is typical for a
# sidewall-to-tread transition on our indoor-lit photos.
_MIN_PEAK_GRADIENT: Final[float] = 15.0

# Edge-density (texture) rib-top detection. The sidewall above the tread is
# smooth (low |Sobel-y|); the rib surface is textured (grooves, sipes, block
# edges -> high |Sobel-y|). Scanning the smoothed per-row |Sobel-y| mean on the
# shoulder columns, the rib-top is the first row where the signal crosses
# `_EDGE_DENSITY_CROSS_FRAC` of its (max - min). Tuned on the 7 labelled real
# photos (tyre1+tyre2 coin shots, 2026-11-29): depth error < 1 mm on 5 of 7
# vs. 3.46 mm MAE for the plain shoulder-median brightness fallback.
_EDGE_SOBEL_KSIZE: Final[int] = 5
# 15-row box smoothing (down from 25) preserves the step at the rib top while
# still averaging out JPEG texture; cross-fraction 0.6 (up from 0.5) sits above
# the mid-range spikes created by sidewall markings and asymmetric lighting,
# which the larger shoulder margin can no longer always suppress.
_EDGE_SMOOTH_PX: Final[int] = 15
_EDGE_DENSITY_CROSS_FRAC: Final[float] = 0.6
_EDGE_MIN_DYN_RANGE: Final[float] = 3.0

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


def _shoulder_rib_top_y_gradient(
    gray: np.ndarray,
    roi_mask: np.ndarray,
    col_start: int,
    col_end: int,
    row_top: int,
    row_bottom: int,
    scan_from: int,
) -> float | None:
    """Return the row with the largest brightness jump (sidewall -> rib) below ``scan_from``.

    The shoulder column transitions from darker (sidewall/background, above the
    rib) to brighter (tread rib surface, at and below the rib top). The *largest
    positive gradient* on the smoothed row-mean profile is the rib top. Scanning
    only from ``scan_from`` downward prevents the detector from latching onto a
    glare band *above* the coin (lens flare, camera-case highlight).

    Returns ``None`` when the peak gradient is below :data:`_MIN_PEAK_GRADIENT`
    (weak signal; shoulder-median fallback handles that case).
    """
    h, w = gray.shape
    col_start = max(0, col_start)
    col_end = min(w, col_end)
    row_top = max(0, row_top)
    row_bottom = min(h - 1, row_bottom)
    scan_from = max(row_top, min(scan_from, row_bottom))
    if col_end <= col_start or row_bottom - row_top < 4 * _GRADIENT_HALF_WINDOW_PX:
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

    # Smoothing to suppress JPEG/noise texture before finite-difference.
    k = _GRADIENT_HALF_WINDOW_PX
    if row_mean.size <= 2 * k:
        return None
    kernel = np.ones(k, dtype=np.float64) / float(k)
    smoothed = np.convolve(row_mean, kernel, mode="same")

    # Signed gradient = smoothed[y+k] - smoothed[y-k].
    grad = np.zeros_like(smoothed)
    grad[k:-k] = smoothed[2 * k :] - smoothed[: -2 * k]

    # Restrict to rows at/below `scan_from` (local index).
    local_start = max(k, scan_from - row_top)
    local_end = max(local_start + 1, grad.size - k)
    if local_end <= local_start:
        return None
    sub = grad[local_start:local_end]
    peak_rel = int(np.argmax(sub))
    peak_val = float(sub[peak_rel])
    if peak_val < _MIN_PEAK_GRADIENT:
        return None
    return float(local_start + peak_rel + row_top)


def _shoulder_rib_top_y_edge_density(
    gray: np.ndarray,
    roi_mask: np.ndarray,
    col_start: int,
    col_end: int,
    row_top: int,
    row_bottom: int,
) -> float | None:
    """Return the topmost row whose shoulder-band edge density clears half the dynamic range.

    Uses |Sobel-y| as a cheap "textured vs smooth" signal: the rib surface
    outside the coin is covered in short horizontal edges (block tops, sipes,
    groove walls) whereas the sidewall above the tread is smooth. Per-row mean
    of |Sobel-y| is smoothed with a box kernel; the rib-top is the first row
    where the smoothed signal exceeds ``min + _EDGE_DENSITY_CROSS_FRAC * (max -
    min)``. ROI-masked columns only.

    Returns ``None`` when the shoulder is too thin, too few valid rows exist,
    or the dynamic range is below ``_EDGE_MIN_DYN_RANGE`` (uniform / featureless
    shoulder -- caller should fall back to the brightness heuristic).
    """
    h, w = gray.shape
    col_start = max(0, col_start)
    col_end = min(w, col_end)
    row_top = max(0, row_top)
    row_bottom = min(h - 1, row_bottom)
    if col_end <= col_start or row_bottom <= row_top + _EDGE_SMOOTH_PX:
        return None

    sob = cv2.Sobel(gray, cv2.CV_64F, 0, 1, ksize=_EDGE_SOBEL_KSIZE)
    sob_abs = np.abs(sob)

    band = sob_abs[row_top : row_bottom + 1, col_start:col_end]
    mask_band = roi_mask[row_top : row_bottom + 1, col_start:col_end] > 0
    valid_per_row = mask_band.sum(axis=1)
    row_sum = (band * mask_band).sum(axis=1)
    valid_rows = valid_per_row > 0
    if valid_rows.sum() < _MIN_SHOULDER_ROWS:
        return None

    row_mean = np.zeros(band.shape[0], dtype=np.float64)
    row_mean[valid_rows] = row_sum[valid_rows] / valid_per_row[valid_rows]

    k = max(1, _EDGE_SMOOTH_PX)
    if row_mean.size <= k:
        return None
    kernel = np.ones(k, dtype=np.float64) / float(k)
    smoothed = np.convolve(row_mean, kernel, mode="same")

    v_min = float(np.min(smoothed))
    v_max = float(np.max(smoothed))
    if v_max - v_min < _EDGE_MIN_DYN_RANGE:
        return None

    threshold = v_min + _EDGE_DENSITY_CROSS_FRAC * (v_max - v_min)
    bright = smoothed >= threshold
    idx = np.where(bright)[0]
    if idx.size == 0:
        return None
    return float(idx[0] + row_top)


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

    shoulder_margin_px = max(1, round(_SHOULDER_MARGIN_FRAC_A * a_px))
    left_col_end = max(slab_left, coin_left_edge - shoulder_margin_px)
    left_col_start = max(slab_left, left_col_end - _SHOULDER_THICKNESS_PX)

    right_col_start = min(slab_right, coin_right_edge + shoulder_margin_px)
    right_col_end = min(slab_right, right_col_start + _SHOULDER_THICKNESS_PX)

    # Vertical window for the rib-surface search. The rib surface is always at
    # or below ``coin_top_y`` (the coin's top sticks up out of the groove by
    # ``coin_diameter - depth`` mm). Starting the search at coin_top avoids the
    # shoulder-median latching onto the bright sidewall above the tread. The
    # lower bound is capped at ``coin_top + 1.1 * coin_diameter_px``: physically
    # the rib top can be at most ``coin_diameter_mm`` below coin_top (depth = 0
    # case), so 1.1 * 2 * a_px gives a 10% margin.
    coin_top_y_px = max(0, round(cy - b_px))
    row_top = coin_top_y_px
    row_bottom = min(h - 1, coin_top_y_px + round(2.2 * a_px))

    # Rib-top locator: topmost row whose shoulder-band |Sobel-y| crosses half
    # the dynamic range. The sidewall above the tread is smooth (low |Sobel-y|);
    # the rib surface outside the coin is textured (block edges, sipes, groove
    # walls). Falls back to the brightness heuristic ``_shoulder_rib_top_y``
    # when the edge-density signal is flat (featureless shoulder).
    #
    # The gradient-peak variant (``_shoulder_rib_top_y_gradient``) was tested on
    # our 6 labelled photos and systematically latched onto the coin-bottom
    # transition rather than the rib-top one, giving depth ~0 mm; shoulder-
    # median (topmost row passing the dynamic-range half-threshold) tracks the
    # rib leading edge better on these phone shots.
    left_edge = _shoulder_rib_top_y_edge_density(
        gray, roi_mask, left_col_start, left_col_end, row_top, row_bottom
    )
    right_edge = _shoulder_rib_top_y_edge_density(
        gray, roi_mask, right_col_start, right_col_end, row_top, row_bottom
    )
    edge_candidates = [y for y in (left_edge, right_edge) if y is not None]
    if edge_candidates:
        candidates: list[float] = edge_candidates
        method = "edge-density"
    else:
        left_y = _shoulder_rib_top_y(gray, roi_mask, left_col_start, left_col_end, row_top, row_bottom)
        right_y = _shoulder_rib_top_y(gray, roi_mask, right_col_start, right_col_end, row_top, row_bottom)
        candidates = [y for y in (left_y, right_y) if y is not None]
        method = "shoulder-median"
    logger.debug("groove_from_coin_roi: rib_top_y method=%s candidates=%d", method, len(candidates))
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
