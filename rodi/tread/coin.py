"""Stage-2 coin detector: find a €1 coin as an ellipse in a BGR image.

Returns a ranked list of :class:`CoinDetection` objects; does not assign
groove zones (stage 4) or compute depth (stage 6).

Units: all ``_px`` values are in pixels.  No I/O; pure function.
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
# Tunable constants (source: initial sweep on synthetic fixtures; re-tune on
# real photos once the coin-in-groove dataset lands).
# ---------------------------------------------------------------------------

# Minimum number of contour points required before attempting ellipse fit.
# Below this the fit is degenerate (cv2.fitEllipse needs >= 5 points).
_MIN_CONTOUR_PTS: int = 40

# Minimum area enclosed by a contour to avoid tiny noise blobs (px²).
_MIN_CONTOUR_AREA_PX2: float = 500.0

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


# ---------------------------------------------------------------------------
# Private helpers
# ---------------------------------------------------------------------------


def _compute_fit_residual_px(
    contour_pts: np.ndarray,
    ellipse_cv: _EllipseCv,
) -> float:
    """Return RMS distance of contour points to the fitted ellipse boundary.

    Parameters
    ----------
    contour_pts:
        Array of shape (N, 2) with float (x, y) coordinates.
    ellipse_cv:
        Output of ``cv2.fitEllipse``: (center, full_axes, angle_deg).

    Returns
    -------
    float
        RMS residual in pixels; strictly positive for N > 0.
    """
    (cx, cy), (w_full, h_full), angle_deg = ellipse_cv
    a = h_full / 2.0  # semi-major (larger half-axis)
    b = w_full / 2.0  # semi-minor (smaller half-axis)
    theta = math.radians(angle_deg)  # OpenCV angle: major axis from vertical

    # Rotate points into the ellipse's local frame (major axis along y).
    dx = contour_pts[:, 0] - cx
    dy = contour_pts[:, 1] - cy
    cos_t = math.cos(theta)
    sin_t = math.sin(theta)
    # OpenCV's angle rotates from y-axis; apply the same rotation.
    x_loc = dx * cos_t + dy * sin_t
    y_loc = -dx * sin_t + dy * cos_t

    # Algebraic distance squared to the ellipse; approximate RMS via radial ratio.
    # Use the radial rescaling method: ratio = sqrt((x/a)^2 + (y/b)^2); distance
    # from the boundary is approximately |ratio - 1| * a * b / sqrt((bx)^2+(ay)^2).
    if a <= 0 or b <= 0:
        return float("inf")

    ratio = np.sqrt((x_loc / a) ** 2 + (y_loc / b) ** 2)
    # Scale factor: distance ≈ |ratio - 1| * sqrt((bx)^2 + (ay)^2) / sqrt(x^2+y^2)
    # Simplified: d ≈ |ratio-1| * a*b / sqrt((b*x_loc)^2 + (a*y_loc)^2 + 1e-9)
    denom = np.sqrt((b * x_loc) ** 2 + (a * y_loc) ** 2 + 1e-9)
    dist_px = np.abs(ratio - 1.0) * a * b / denom
    rms = float(np.sqrt(np.mean(dist_px**2)))
    return max(rms, 1e-6)  # never exactly zero


def _build_ellipse(ellipse_cv: _EllipseCv) -> Ellipse:
    """Convert a ``cv2.fitEllipse`` result to an :class:`Ellipse` dataclass.

    ``cv2.fitEllipse`` convention:
    - ``center`` = (cx, cy) in pixels
    - ``axes`` = (full_width, full_height) where height >= width
    - ``angle_deg`` = angle of the *height* axis from the positive y-axis

    We store semi-axes (a_px >= b_px) and theta_rad from the positive x-axis.
    """
    (cx, cy), (w_full, h_full), angle_deg = ellipse_cv
    # a_px = semi-major = larger half; b_px = semi-minor = smaller half
    a_px = max(w_full, h_full) / 2.0
    b_px = min(w_full, h_full) / 2.0
    # OpenCV angle_deg: angle of the larger axis from the positive y-axis.
    # Convert to angle from positive x-axis:
    theta_rad = math.pi / 2.0 - math.radians(angle_deg)
    return Ellipse(cx_px=cx, cy_px=cy, a_px=a_px, b_px=b_px, theta_rad=theta_rad)


def _score(ellipse: Ellipse, residual_px: float) -> float:
    """Compute a detection quality score in [0, 1].

    Higher is better.  Components:
    - ``roundness``: b/a (1 = perfect circle, 0 = degenerate line)
    - ``inv_residual``: reward small fit residual relative to semi-major axis
    - ``size_prior``: soft preference for larger coins (more signal)
    """
    roundness = ellipse.aspect_ratio  # in [0, 1]
    inv_residual = 1.0 / (1.0 + residual_px / max(ellipse.a_px, 1.0))
    # Size prior: soft sigmoid centred at 50 px semi-major; always in (0,1).
    size_prior = 1.0 / (1.0 + math.exp(-0.05 * (ellipse.a_px - 50.0)))
    score = roundness * inv_residual * size_prior
    return float(np.clip(score, 0.0, 1.0))


def _auto_canny(gray: np.ndarray) -> np.ndarray:
    """Canny edge detection with Otsu-derived thresholds for adaptivity."""
    # Otsu threshold gives the natural foreground/background split.
    otsu_val, _ = cv2.threshold(gray, 0, 255, cv2.THRESH_BINARY + cv2.THRESH_OTSU)
    low = max(int(otsu_val * 0.5), _CANNY_LOW)
    high = max(int(otsu_val), _CANNY_HIGH)
    return cv2.Canny(gray, low, high)


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


_DEFAULT_COIN_SPEC = CoinSpec()


def detect_coins(
    bgr: np.ndarray,
    *,
    spec: CoinSpec | None = None,
) -> list[CoinDetection]:
    """Detect €1-sized coin candidates as ellipses in a BGR image.

    Parameters
    ----------
    bgr:
        BGR uint8 image (OpenCV native format).  Must be non-empty.
    spec:
        Physical coin specification (default: €1 nominal dimensions).

    Returns
    -------
    list[CoinDetection]
        Detected coin candidates sorted by ``score`` descending.
        Returns ``[]`` when no suitable ellipse is found or the image is blank.

    Notes
    -----
    Does not assign groove indices (``groove_idx`` is always ``None``).
    Does not raise; returns ``[]`` on degenerate input.
    """
    _spec = spec if spec is not None else _DEFAULT_COIN_SPEC
    logger.debug(
        "detect_coins: spec rim_mm=%.2f diameter_mm=%.2f",
        _spec.rim_mm,
        _spec.diameter_mm,
    )

    if bgr is None or bgr.size == 0:
        logger.debug("detect_coins: empty image, returning []")
        return []

    h, w = bgr.shape[:2]
    if h < 10 or w < 10:
        logger.debug("detect_coins: image too small (%dx%d), returning []", w, h)
        return []

    # --- Preprocessing ---
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    # Light blur to suppress 2% noise from synthetic fixtures and JPEG artefacts.
    blurred = cv2.GaussianBlur(gray, (5, 5), 0)
    edges = _auto_canny(blurred)

    # --- Contour extraction ---
    contours, _ = cv2.findContours(edges, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)
    logger.debug("detect_coins: found %d raw contours", len(contours))

    detections: list[CoinDetection] = []

    for cnt in contours:
        # Need >= 5 points for fitEllipse; apply min-pts filter too.
        if len(cnt) < max(5, _MIN_CONTOUR_PTS):
            continue

        area = float(cv2.contourArea(cnt))
        if area < _MIN_CONTOUR_AREA_PX2:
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

        aspect = b_px / a_px
        if aspect < _MIN_ASPECT_RATIO:
            logger.debug(
                "detect_coins: contour aspect %.3f < %.3f, skipped",
                aspect,
                _MIN_ASPECT_RATIO,
            )
            continue

        # Contour points as float (x, y) array for residual computation.
        pts = cnt.reshape(-1, 2).astype(np.float64)
        residual_px = _compute_fit_residual_px(pts, ellipse_cv)

        max_residual_px = _MAX_RESIDUAL_FRAC * a_px
        if residual_px > max_residual_px:
            logger.debug(
                "detect_coins: residual %.2f px > limit %.2f px, skipped",
                residual_px,
                max_residual_px,
            )
            continue

        ellipse = _build_ellipse(ellipse_cv)
        sc = _score(ellipse, residual_px)
        detections.append(CoinDetection(ellipse=ellipse, fit_residual_px=residual_px, score=sc))
        logger.debug(
            "detect_coins: candidate cx=%.1f cy=%.1f a=%.1f b=%.1f residual=%.3f score=%.3f",
            cx,
            cy,
            ellipse.a_px,
            ellipse.b_px,
            residual_px,
            sc,
        )

    detections.sort(key=lambda d: d.score, reverse=True)
    logger.info("detect_coins: returning %d detection(s)", len(detections))
    return detections
