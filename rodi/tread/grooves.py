"""Stage 3: groove segmentation for the L3 tread-depth pipeline.

Detects longitudinal dark bands (grooves) in a top-down tread photo using a
column-projection approach:

1. Apply CLAHE to the grey channel (within the ROI mask) to boost contrast.
2. Compute the per-column mean luminance restricted to ROI rows.
3. Invert and smooth the profile -> valleys become peaks.
4. Find peaks by prominence (seed threshold: 0.2 x dynamic range).
5. Compute full-width-at-half-prominence (FWHP) for each peak = ``width_px``.
6. Drop grooves whose centre column touches the frame edge.
7. Build ``Groove`` dataclasses sorted left-to-right by x-centre.

Returns ``[]`` when no clear grooves are found (degenerate or blank input).
Units: all pixel-based attributes are in pixels.

Public API
----------
find_grooves(pre: Preprocessed) -> list[Groove]
"""

from __future__ import annotations

import logging
from typing import Final

import cv2
import numpy as np

from rodi.tread.types import Groove, Preprocessed

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tuning constants (seed values — plan §9; tune on labelled data)
# ---------------------------------------------------------------------------

# Minimum peak prominence as a fraction of the profile's dynamic range.
# Source: plan §9 "groove segmentation column-projection prominence seed: 0.2"
_PROMINENCE_FRAC: Final[float] = 0.20

# Gaussian smoothing sigma (columns) applied to the inverted profile before
# peak detection.  Reduces noise from tread block texture without hiding narrow
# grooves (empirical seed: 3 px).
_SMOOTH_SIGMA_PX: Final[int] = 3

# Maximum number of grooves to return; tyres have at most 4-5 main grooves.
_MAX_GROOVES: Final[int] = 6

# Minimum number of ROI rows that a column must have to be considered valid.
_MIN_ROI_ROWS: Final[int] = 5

# CLAHE parameters (OpenCV defaults are clip=2.0, tile=8x8; keep them).
_CLAHE_CLIP: Final[float] = 2.0
_CLAHE_TILE: Final[int] = 8

# Edge-margin: grooves whose x-centre is within this many pixels of the
# frame border are discarded (likely frame artefacts, not real grooves).
_EDGE_MARGIN_PX: Final[int] = 5

# Minimum spacing between groove centres as a fraction of image width, used
# for non-maximum suppression.  Prevents sub-grooves or texture dips within
# the same main groove from being reported as separate grooves.
# Source: empirical — typical main groove spacing on a 185/65 tyre ≥ ~5% tyre width.
_NMS_SPACING_FRAC: Final[float] = 0.05


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _gaussian_smooth_1d(arr: np.ndarray, sigma: int) -> np.ndarray:
    """Smooth a 1-D float array with a Gaussian kernel of radius ``sigma``.

    Pure numpy implementation — no scipy dependency.  Returns a float64 array
    of the same length.  ``sigma=0`` returns a copy of the input unchanged.
    """
    if sigma <= 0:
        return arr.astype(np.float64)
    # Build a small Gaussian kernel (truncated at 3 sigma)
    radius = max(1, 3 * sigma)
    xs = np.arange(-radius, radius + 1, dtype=np.float64)
    kernel = np.exp(-0.5 * (xs / sigma) ** 2)
    kernel /= kernel.sum()
    return np.convolve(arr.astype(np.float64), kernel, mode="same")


def _column_mean_in_roi(gray_clahe: np.ndarray, roi_mask: np.ndarray) -> np.ndarray:
    """Return per-column mean luminance restricted to ROI rows (float64).

    Columns with fewer than ``_MIN_ROI_ROWS`` valid rows are filled with the
    array-wide mean to avoid spurious peaks at sparse-ROI columns.
    """
    _h, w = gray_clahe.shape
    profile = np.empty(w, dtype=np.float64)
    roi_bool = roi_mask > 0  # (H, W) boolean

    # Number of valid ROI rows per column
    col_counts = roi_bool.sum(axis=0).astype(np.float64)  # (W,)
    # Sum of luminance in ROI per column
    masked = gray_clahe.astype(np.float64)
    masked[~roi_bool] = 0.0
    col_sums = masked.sum(axis=0)  # (W,)

    valid = col_counts >= _MIN_ROI_ROWS
    profile[valid] = col_sums[valid] / col_counts[valid]
    # Fill sparse/empty columns with global mean so they don't become peaks.
    global_mean = float(profile[valid].mean()) if valid.any() else 128.0
    profile[~valid] = global_mean
    return profile


def _find_peaks_numpy(
    inverted: np.ndarray,
    min_prominence: float,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Find local maxima in *inverted* by prominence without scipy.

    Returns ``(peak_indices, prominences, widths_px)`` as 1-D arrays of the
    same length.  A peak at index ``i`` is a local max relative to its
    immediate neighbours, with prominence >= ``min_prominence``.

    Prominence of peak ``p`` = profile[p] - max(min-on-left, min-on-right)
    where the mins are computed by scanning outward to the next higher peak.

    Width = full-width-at-half-prominence (FWHP), computed by linear
    interpolation on the profile around each peak.
    """
    n = len(inverted)
    if n < 3:
        return np.array([], dtype=int), np.array([]), np.array([])

    # Find local maxima including flat-topped peaks (plateau centres).
    # A run [i..j] of equal values is a peak iff it is strictly greater than
    # its left neighbour (or at the array start) and its right neighbour (or end).
    # This handles both single-column peaks and wide rectangular bands.
    cand_list: list[int] = []
    i = 0
    while i < n:
        j = i
        # Extend the run as long as values are equal
        while j + 1 < n and inverted[j + 1] == inverted[j]:
            j += 1
        # Check strict-greater-than on both sides
        left_val = inverted[i - 1] if i > 0 else -np.inf
        right_val = inverted[j + 1] if j + 1 < n else -np.inf
        if inverted[i] > left_val and inverted[i] > right_val:
            cand_list.append((i + j) // 2)
        i = j + 1

    if not cand_list:
        return np.array([], dtype=int), np.array([]), np.array([])

    cands = np.array(cand_list, dtype=int)

    # Compute prominence for each candidate
    prominences: list[float] = []
    for idx in cands:
        height = inverted[idx]
        # Left base: minimum from idx leftward until a higher peak or edge
        left_min = float(np.min(inverted[:idx])) if idx > 0 else height
        # Right base: minimum from idx rightward until a higher peak or edge
        right_min = float(np.min(inverted[idx + 1 :])) if idx < n - 1 else height
        base = max(left_min, right_min)
        prominences.append(height - base)

    prom_arr = np.array(prominences, dtype=np.float64)

    # Keep only peaks with sufficient prominence
    keep = prom_arr >= min_prominence
    peaks = cands[keep]
    proms = prom_arr[keep]

    if len(peaks) == 0:
        return np.array([], dtype=int), np.array([]), np.array([])

    # Compute FWHP widths
    widths: list[float] = []
    for pk, prom in zip(peaks, proms, strict=True):
        half_height = inverted[pk] - prom * 0.5
        # Scan left for half-height crossing
        left_x: float = float(pk)
        for li in range(pk - 1, -1, -1):
            if inverted[li] <= half_height:
                # Linear interpolation
                if inverted[li + 1] != inverted[li]:
                    left_x = li + (half_height - inverted[li]) / (inverted[li + 1] - inverted[li])
                else:
                    left_x = float(li)
                break
        # Scan right for half-height crossing
        right_x: float = float(pk)
        for ri in range(pk + 1, n):
            if inverted[ri] <= half_height:
                if inverted[ri] != inverted[ri - 1]:
                    right_x = ri - 1 + (inverted[ri - 1] - half_height) / (inverted[ri - 1] - inverted[ri])
                else:
                    right_x = float(ri)
                break
        widths.append(max(1.0, right_x - left_x))

    return peaks, proms, np.array(widths, dtype=np.float64)


def _rib_top_y_mean(
    gray: np.ndarray,
    roi_mask: np.ndarray,
    x_centre: int,
    width_px: float,
) -> float:
    """Estimate the rib surface row as the median y of bright pixels in shoulders.

    Looks at the two columns immediately outside the groove (at ``x_centre
    ± width_px/2 ± 1``), restricted to the ROI, and returns the median row
    index of the top ``20%`` brightest pixels in those columns.

    Returns the row of the ROI top (``roi_top_y``) if no bright pixels are
    found (degenerate case).
    """
    h = gray.shape[0]
    half_w = int(width_px / 2.0) + 1
    left_col = max(0, x_centre - half_w - 1)
    right_col = min(gray.shape[1] - 1, x_centre + half_w + 1)

    roi_rows = np.where(roi_mask[:, x_centre] > 0)[0]
    roi_top = int(roi_rows[0]) if len(roi_rows) > 0 else 0
    roi_bottom = int(roi_rows[-1]) if len(roi_rows) > 0 else h - 1

    bright_rows: list[int] = []
    for col in (left_col, right_col):
        col_vals = gray[roi_top:roi_bottom, col].astype(np.float64)
        if len(col_vals) == 0:
            continue
        threshold = np.percentile(col_vals, 80)
        rows = np.where(col_vals >= threshold)[0] + roi_top
        bright_rows.extend(rows.tolist())

    if not bright_rows:
        return float(roi_top)
    return float(np.median(bright_rows))


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def find_grooves(pre: Preprocessed) -> list[Groove]:
    """Detect longitudinal grooves in a preprocessed top-down tread image.

    Applies CLAHE to enhance contrast, computes a column-projection luminance
    profile inside the ROI mask, then locates dark-band valleys as prominent
    peaks on the inverted profile.

    Parameters
    ----------
    pre:
        Output of stage 1 (``Preprocessed``).  All arrays must have matching
        spatial dimensions ``(H, W)``.

    Returns
    -------
    list[Groove]
        0-6 grooves sorted left-to-right by x-centre column.  Returns ``[]``
        when no clear grooves are found (blank image, degenerate ROI, or
        insufficient contrast).  Never raises.
    """
    h, w = pre.gray.shape

    if h < 10 or w < 10:
        logger.warning("find_grooves: image too small (%dx%d), returning []", h, w)
        return []

    # --- Stage 3a: CLAHE on the grey channel ---
    clahe = cv2.createCLAHE(clipLimit=_CLAHE_CLIP, tileGridSize=(_CLAHE_TILE, _CLAHE_TILE))
    gray_clahe = clahe.apply(pre.gray)

    # --- Stage 3b: column-projection mean within ROI ---
    profile = _column_mean_in_roi(gray_clahe, pre.roi_mask)

    # Invert: grooves (dark columns) become peaks
    inverted = float(np.max(profile)) - profile

    dyn_range = float(np.max(inverted) - np.min(inverted))
    if dyn_range < 1.0:
        logger.debug("find_grooves: flat profile (dyn_range=%.2f), returning []", dyn_range)
        return []

    # --- Stage 3c: smooth and detect peaks by prominence ---
    smoothed = _gaussian_smooth_1d(inverted, _SMOOTH_SIGMA_PX)
    min_prom = _PROMINENCE_FRAC * float(smoothed.max() - smoothed.min())

    peaks, _proms, widths = _find_peaks_numpy(smoothed, min_prominence=min_prom)

    if len(peaks) == 0:
        logger.debug("find_grooves: no peaks above prominence threshold")
        return []

    # --- Stage 3d: sort by prominence descending, keep at most _MAX_GROOVES ---
    order = np.argsort(-_proms)
    peaks = peaks[order][:_MAX_GROOVES]
    widths = widths[order][:_MAX_GROOVES]

    # Drop peaks that are outliers in width relative to the median.
    # Very narrow peaks (< 1/4 median width) are sub-groove texture, not main grooves.
    # Source: empirical observation that main tyre grooves are width-consistent.
    if len(widths) > 1:
        median_w = float(np.median(widths))
        width_keep = widths >= median_w * 0.25
        peaks = peaks[width_keep]
        widths = widths[width_keep]

    if len(peaks) == 0:
        logger.debug("find_grooves: all peaks dropped by width filter")
        return []

    # Non-maximum suppression: greedy selection sorted by prominence; suppress
    # any peak within _NMS_SPACING_FRAC * image_width of an already-selected peak.
    # Prevents sub-grooves / texture dips inside one main groove from fragmenting it.
    min_spacing_px = max(1, int(w * _NMS_SPACING_FRAC))
    nms_peaks: list[int] = []
    nms_widths: list[float] = []
    for idx in range(len(peaks)):
        x_cand = int(peaks[idx])
        if all(abs(x_cand - x_kept) >= min_spacing_px for x_kept in nms_peaks):
            nms_peaks.append(x_cand)
            nms_widths.append(float(widths[idx]))

    peaks = np.array(nms_peaks, dtype=int)
    widths = np.array(nms_widths, dtype=np.float64)

    # --- Stage 3e: drop edge-touching grooves and build Groove objects ---
    roi_rows_global = np.where(pre.roi_mask.max(axis=1) > 0)[0]
    y_top = int(roi_rows_global[0]) if len(roi_rows_global) > 0 else 0
    y_bottom = int(roi_rows_global[-1]) if len(roi_rows_global) > 0 else h - 1

    grooves: list[Groove] = []
    for rank, (x_centre, width_px) in enumerate(zip(peaks.tolist(), widths.tolist(), strict=True)):
        x_int = int(x_centre)
        # Drop grooves touching the frame edge
        if x_int < _EDGE_MARGIN_PX or x_int >= w - _EDGE_MARGIN_PX:
            logger.debug("find_grooves: dropping edge groove at x=%d", x_int)
            continue

        rib_y = _rib_top_y_mean(pre.gray, pre.roi_mask, x_int, width_px)

        grooves.append(
            Groove(
                index=rank,  # re-indexed after sort below
                axis_p1=(x_int, y_top),
                axis_p2=(x_int, y_bottom),
                width_px=float(width_px),
                rib_top_y_mean=rib_y,
            )
        )

    # Sort left-to-right by x-centre and re-assign index
    grooves.sort(key=lambda g: g.axis_p1[0])

    # Width-consistency filter: drop the width-outlier groove until all remaining
    # grooves satisfy max_width <= 2 * min_width.  Removes boundary/shadow bands
    # that are systematically wider or narrower than the main grooves.
    # We drop the groove most deviant from the median width at each iteration,
    # but never reduce below 1 groove (the caller decides whether the result is
    # usable).
    while len(grooves) > 1:
        ws = np.array([g.width_px for g in grooves])
        if ws.max() <= 2.0 * ws.min():
            break
        med_w = float(np.median(ws))
        worst_i = int(np.argmax(np.abs(ws - med_w)))
        logger.debug(
            "find_grooves: dropping width-outlier groove at x=%d (width=%.1f)",
            grooves[worst_i].axis_p1[0],
            grooves[worst_i].width_px,
        )
        grooves.pop(worst_i)

    grooves = [
        Groove(
            index=i,
            axis_p1=g.axis_p1,
            axis_p2=g.axis_p2,
            width_px=g.width_px,
            rib_top_y_mean=g.rib_top_y_mean,
        )
        for i, g in enumerate(grooves)
    ]

    logger.debug("find_grooves: found %d grooves", len(grooves))
    return grooves
