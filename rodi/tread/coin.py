"""Stage-2 coin detector: find a 1-euro coin as an ellipse in a BGR image.

Two complementary detection paths, unioned and deduplicated:

1.  ``_detect_via_gold_hough`` (added for real phone photos). Downscales to
    short-side 1024 px, runs ``cv2.HoughCircles`` on the blurred greyscale,
    and keeps only circles whose inner disc is dominated by gold-coloured
    pixels (HSV hue 12-35, S >= 70, V >= 60). This rejects alloy-wheel bolts,
    rim features, and human skin even though skin is warm-coloured.
2.  ``_detect_via_ellipse`` (original path, kept for synthetic fixtures and
    non-gold references). Canny -> external contours -> ``fitEllipse`` with
    a residual gate. Contour-size thresholds now scale with image area so
    the same code handles a 400 px test fixture and a 4096 px phone photo.

Both paths return ellipses in the **original** pixel frame; the Hough path
upscales its (cx, cy, r) results by the downscale factor. Candidates from
both paths are merged, deduplicated (any candidate within 0.6 * max_a of a
higher-scoring one is dropped), and sorted by score.

Units: all ``_px`` values are in pixels. No I/O; pure function.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence

import cv2
import numpy as np

from rodi.tread.types import CoinDetection, CoinSpec, Ellipse

_EllipseCv = tuple[Sequence[float], Sequence[float], float]

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Tunable constants
# ---------------------------------------------------------------------------

# Ellipse-contour path: thresholds that worked on the synthetic 400-500 px
# fixtures. Scaled with image area for real phone photos; see
# ``_scaled_contour_thresholds``.
_BASE_MIN_CONTOUR_PTS: int = 40  # at 400 px baseline
_BASE_MIN_CONTOUR_AREA_PX2: float = 500.0  # at 400 px baseline
_BASE_SHORT_SIDE_PX: int = 400  # synthetic fixture reference

# Minimum ellipse aspect ratio (b/a) to reject very oblique / pencil-thin fits.
# 0.75 is permissive enough for a slightly tilted phone shot.
_MIN_ASPECT_RATIO: float = 0.75

# Maximum fit residual as a fraction of the semi-major axis.
# 5 % of a_px is generous but handles noise from JPEG/real images.
_MAX_RESIDUAL_FRAC: float = 0.05

# Canny edge thresholds (Otsu-based auto threshold is used instead; kept as
# fallback constants in case the image is uniform).
_CANNY_LOW: int = 30
_CANNY_HIGH: int = 100

# Hough+gold path: calibrated on data/own/tread/coin_examples/ (17 photos)
# -- all 17 hit with the parameters below. Source: experiment logged in
# docs/experiments/l3.md (coin detector v2, 2026-11-29).
_HOUGH_TARGET_SHORT_SIDE_PX: int = 1024  # Hough on full-res is too slow (~15 s)
_HOUGH_MIN_RADIUS_FRAC: float = 0.04  # of downscaled short side
_HOUGH_MAX_RADIUS_FRAC: float = 0.22
_HOUGH_MIN_DIST_FRAC: float = 0.08
_HOUGH_PARAM1: int = 150
_HOUGH_PARAM2: int = 30
_HOUGH_DP: float = 1.2
_HOUGH_BLUR_KSIZE: int = 9

# Gold HSV window (OpenCV hue 0-180). Measured on the 17 coin_examples: the
# 1-euro bimetallic rim+core together occupy hue ~14-30, S >= 80, V >= 100;
# skin is narrower-saturation, so S >= 70 is a safe floor.
_GOLD_HUE_LO: int = 12
_GOLD_HUE_HI: int = 35
_GOLD_SAT_MIN: int = 70
_GOLD_VAL_MIN: int = 60
_MIN_GOLD_FRAC: float = 0.25  # below this -> not a coin

# NMS: two candidates whose centres are within ``_NMS_OVERLAP_FRAC`` *
# max(a_px, a_px_other) are considered the same coin; keep the higher score.
_NMS_OVERLAP_FRAC: float = 0.6


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _scaled_contour_thresholds(short_side_px: int) -> tuple[int, float]:
    """Return (min_contour_pts, min_contour_area_px2) scaled to *short_side_px*.

    Scaling is linear in short-side for perimeter (points), quadratic for area.
    Both are clamped to the synthetic-fixture baseline at 400 px so the old
    tests continue to pass unchanged.
    """
    ratio = max(1.0, short_side_px / _BASE_SHORT_SIDE_PX)
    min_pts = max(_BASE_MIN_CONTOUR_PTS, round(_BASE_MIN_CONTOUR_PTS * ratio))
    min_area = max(_BASE_MIN_CONTOUR_AREA_PX2, _BASE_MIN_CONTOUR_AREA_PX2 * ratio * ratio)
    return min_pts, min_area


def _compute_fit_residual_px(
    contour_pts: np.ndarray,
    ellipse_cv: _EllipseCv,
) -> float:
    """Return RMS distance of contour points to the fitted ellipse boundary.

    See the project history for the derivation; unchanged from the initial
    synthetic-fixture-era implementation.
    """
    (cx, cy), (w_full, h_full), angle_deg = ellipse_cv
    a = h_full / 2.0
    b = w_full / 2.0
    theta = math.radians(angle_deg)

    dx = contour_pts[:, 0] - cx
    dy = contour_pts[:, 1] - cy
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    x_loc = dx * cos_t + dy * sin_t
    y_loc = -dx * sin_t + dy * cos_t

    if a <= 0 or b <= 0:
        return float("inf")

    ratio = np.sqrt((x_loc / a) ** 2 + (y_loc / b) ** 2)
    denom = np.sqrt((b * x_loc) ** 2 + (a * y_loc) ** 2 + 1e-9)
    dist_px = np.abs(ratio - 1.0) * a * b / denom
    rms = float(np.sqrt(np.mean(dist_px**2)))
    return max(rms, 1e-6)


def _build_ellipse(ellipse_cv: _EllipseCv) -> Ellipse:
    """Convert a ``cv2.fitEllipse`` result to an :class:`Ellipse` dataclass."""
    (cx, cy), (w_full, h_full), angle_deg = ellipse_cv
    a_px = max(w_full, h_full) / 2.0
    b_px = min(w_full, h_full) / 2.0
    theta_rad = math.pi / 2.0 - math.radians(angle_deg)
    return Ellipse(cx_px=cx, cy_px=cy, a_px=a_px, b_px=b_px, theta_rad=theta_rad)


def _score_ellipse(ellipse: Ellipse, residual_px: float) -> float:
    """Score for the contour path: roundness * fit-tightness * size prior."""
    roundness = ellipse.aspect_ratio
    inv_residual = 1.0 / (1.0 + residual_px / max(ellipse.a_px, 1.0))
    size_prior = 1.0 / (1.0 + math.exp(-0.05 * (ellipse.a_px - 50.0)))
    score = roundness * inv_residual * size_prior
    return float(np.clip(score, 0.0, 1.0))


def _score_gold(gold_frac: float, radius_px: float, short_side_small_px: int) -> float:
    """Score for the Hough+gold path: gold fraction * mild size prior.

    Size prior rewards coins occupying 8-20 % of the short side (typical for
    the capture protocol); a very small or near-maximum circle is likely a
    wheel feature or a hand mis-fit.
    """
    norm_r = radius_px / short_side_small_px  # in (0, 0.5]
    # Triangular prior centred at 0.13 (~133 px in a 1024-short image).
    size_prior = max(0.0, 1.0 - abs(norm_r - 0.13) / 0.15)
    return float(np.clip(gold_frac * (0.5 + 0.5 * size_prior), 0.0, 1.0))


def _auto_canny(gray: np.ndarray) -> np.ndarray:
    """Canny edge detection with Otsu-derived thresholds for adaptivity."""
    otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    low = max(int(otsu_val * 0.5), _CANNY_LOW)
    high = max(int(otsu_val), _CANNY_HIGH)
    return cv2.Canny(gray, low, high)


# ---------------------------------------------------------------------------
# Detection paths
# ---------------------------------------------------------------------------


def _detect_via_ellipse(bgr: np.ndarray) -> list[CoinDetection]:
    """Contour + ``fitEllipse`` path. Works on grey-on-white synthetic fixtures.

    Thresholds scale with image short-side so the same gate that admits a
    90-px synthetic coin does not admit a 15-px bolt on a 4096-px phone photo.
    """
    h, w = bgr.shape[:2]
    short = min(h, w)
    min_pts, min_area = _scaled_contour_thresholds(short)

    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = _auto_canny(blurred)

    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    logger.debug(
        "coin/ellipse: %d raw contours (min_pts=%d, min_area=%.0f)",
        len(contours),
        min_pts,
        min_area,
    )

    detections: list[CoinDetection] = []
    for cnt in contours:
        if len(cnt) < max(5, min_pts):
            continue
        area = float(cv2.contourArea(cnt))
        if area < min_area:
            continue
        try:
            ellipse_cv = cv2.fitEllipse(cnt)
        except cv2.error:
            continue
        (cx, cy), (w_full, h_full), _ = ellipse_cv
        a_px = max(w_full, h_full) / 2.0
        b_px = min(w_full, h_full) / 2.0
        if a_px <= 0 or b_px <= 0:
            continue
        if b_px / a_px < _MIN_ASPECT_RATIO:
            continue
        pts = cnt.reshape(-1, 2).astype(np.float64)
        residual_px = _compute_fit_residual_px(pts, ellipse_cv)
        if residual_px > _MAX_RESIDUAL_FRAC * a_px:
            continue
        ellipse = _build_ellipse(ellipse_cv)
        sc = _score_ellipse(ellipse, residual_px)
        detections.append(CoinDetection(ellipse=ellipse, fit_residual_px=residual_px, score=sc))
        logger.debug(
            "coin/ellipse: candidate cx=%.1f cy=%.1f a=%.1f b=%.1f residual=%.3f score=%.3f",
            cx,
            cy,
            ellipse.a_px,
            ellipse.b_px,
            residual_px,
            sc,
        )
    return detections


def _detect_via_gold_hough(bgr: np.ndarray) -> list[CoinDetection]:
    """Hough-circles + gold-fraction path. Works on real phone photos.

    Downscales to short-side ``_HOUGH_TARGET_SHORT_SIDE_PX`` first (Hough on a
    full 4284x5712 is ~15 s and over-detects). Candidates are upscaled back
    to the original frame before being returned.
    """
    h, w = bgr.shape[:2]
    short = min(h, w)
    if short < _HOUGH_TARGET_SHORT_SIDE_PX:
        scale = 1.0
        small = bgr
    else:
        scale = _HOUGH_TARGET_SHORT_SIDE_PX / short
        nw, nh = round(w * scale), round(h * scale)
        small = cv2.resize(bgr, (nw, nh), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(small, cv2.COLOR_BGR2GRAY)
    gray_blur = cv2.GaussianBlur(gray, (_HOUGH_BLUR_KSIZE, _HOUGH_BLUR_KSIZE), 2)
    s_short = min(small.shape[:2])
    min_r = max(5, int(_HOUGH_MIN_RADIUS_FRAC * s_short))
    max_r = max(min_r + 1, int(_HOUGH_MAX_RADIUS_FRAC * s_short))
    min_dist = max(2, int(_HOUGH_MIN_DIST_FRAC * s_short))

    circles = cv2.HoughCircles(
        gray_blur,
        cv2.HOUGH_GRADIENT,
        dp=_HOUGH_DP,
        minDist=min_dist,
        param1=_HOUGH_PARAM1,
        param2=_HOUGH_PARAM2,
        minRadius=min_r,
        maxRadius=max_r,
    )
    if circles is None:
        logger.debug(
            "coin/hough: no circles on %dx%d (short=%d)",
            small.shape[1],
            small.shape[0],
            s_short,
        )
        return []

    hsv = cv2.cvtColor(small, cv2.COLOR_BGR2HSV)
    detections: list[CoinDetection] = []
    for cx, cy, r in circles[0]:
        rr = max(int(r * 0.7), 3)
        y0, y1 = max(0, int(cy) - rr), min(small.shape[0], int(cy) + rr + 1)
        x0, x1 = max(0, int(cx) - rr), min(small.shape[1], int(cx) + rr + 1)
        patch = hsv[y0:y1, x0:x1]
        if patch.size == 0:
            continue
        gold_frac = float(
            (
                (patch[:, :, 0] >= _GOLD_HUE_LO)
                & (patch[:, :, 0] <= _GOLD_HUE_HI)
                & (patch[:, :, 1] >= _GOLD_SAT_MIN)
                & (patch[:, :, 2] >= _GOLD_VAL_MIN)
            ).mean()
        )
        if gold_frac < _MIN_GOLD_FRAC:
            continue
        score = _score_gold(gold_frac, float(r), s_short)
        # Lift back to original frame.
        cx_o = float(cx) / scale
        cy_o = float(cy) / scale
        r_o = float(r) / scale
        # HoughCircles returns circles; treat as a circular ellipse (a=b).
        # Residual approximated as 0.01 * r to avoid zero (downstream uncertainty uses it).
        ellipse = Ellipse(cx_px=cx_o, cy_px=cy_o, a_px=r_o, b_px=r_o, theta_rad=0.0)
        detections.append(CoinDetection(ellipse=ellipse, fit_residual_px=max(0.01 * r_o, 0.1), score=score))
        logger.debug(
            "coin/hough: candidate cx=%.1f cy=%.1f r=%.1f gold=%.2f score=%.3f",
            cx_o,
            cy_o,
            r_o,
            gold_frac,
            score,
        )
    return detections


def _dedupe(detections: list[CoinDetection]) -> list[CoinDetection]:
    """Keep the highest-scoring candidate when two overlap significantly.

    Two candidates overlap when the Euclidean distance between their centres
    is less than ``_NMS_OVERLAP_FRAC * max(a_px_1, a_px_2)``.
    """
    detections = sorted(detections, key=lambda d: d.score, reverse=True)
    kept: list[CoinDetection] = []
    for d in detections:
        overlapping = False
        for k in kept:
            dx = d.ellipse.cx_px - k.ellipse.cx_px
            dy = d.ellipse.cy_px - k.ellipse.cy_px
            max_a = max(d.ellipse.a_px, k.ellipse.a_px)
            if dx * dx + dy * dy < (_NMS_OVERLAP_FRAC * max_a) ** 2:
                overlapping = True
                break
        if not overlapping:
            kept.append(d)
    return kept


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


_DEFAULT_COIN_SPEC = CoinSpec()


def detect_coins(
    bgr: np.ndarray,
    *,
    spec: CoinSpec | None = None,
) -> list[CoinDetection]:
    """Detect 1-euro-sized coin candidates as ellipses in a BGR image.

    Runs two complementary detectors (Hough+gold for real photos, Canny+ellipse
    for synthetic fixtures / grey references) and merges their results.

    Parameters
    ----------
    bgr:
        BGR uint8 image (OpenCV native format). Must be non-empty.
    spec:
        Physical coin specification (default: 1-euro nominal dimensions).
        Reserved for future colour-aware tuning; not yet consumed by the
        detector.

    Returns
    -------
    list[CoinDetection]
        Detected coin candidates sorted by ``score`` descending.
        Returns ``[]`` when no suitable ellipse/circle is found or the image
        is blank.

    Notes
    -----
    - Does not assign groove indices (``groove_idx`` is always ``None``).
    - Does not raise; returns ``[]`` on degenerate input.
    - The ``spec`` argument is accepted but unused; it is wired for future
      colour-prior tuning without a public-API break.
    """
    _spec = spec if spec is not None else _DEFAULT_COIN_SPEC
    logger.debug(
        "detect_coins: spec rim_mm=%.2f diameter_mm=%.2f",
        _spec.rim_mm,
        _spec.diameter_mm,
    )

    if bgr is None or bgr.size == 0:
        return []
    h, w = bgr.shape[:2]
    if h < 10 or w < 10:
        return []

    ellipse_hits = _detect_via_ellipse(bgr)
    hough_hits = _detect_via_gold_hough(bgr) if min(h, w) >= 200 else []

    merged = _dedupe(ellipse_hits + hough_hits)
    logger.info(
        "detect_coins: ellipse=%d hough=%d merged=%d",
        len(ellipse_hits),
        len(hough_hits),
        len(merged),
    )
    return merged
