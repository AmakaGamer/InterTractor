"""Frozen dataclasses for the L3 tread-depth pipeline (stage 2 and onward).

All ``_px`` attributes are in pixels, ``_mm`` in millimetres, ``_rad`` in
radians.  These types are **internal** to ``rodi.tread``; the Pydantic boundary
is only the final :class:`~rodi.contracts.TreadResult`.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass, field

import numpy as np

from rodi.contracts import Flag

logger = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Coin specification (physical constants for a €1 coin, measurable by calipers)
# ---------------------------------------------------------------------------

# Default values: €1 coin nominal dimensions (source: ECB specifications;
# measure each individual coin to override for best accuracy).
_DEFAULT_RIM_MM: float = 3.50  # coin rim height (mm) — plan §1
_DEFAULT_DIAMETER_MM: float = 23.25  # coin nominal diameter (mm) — plan §1


@dataclass(frozen=True)
class CoinSpec:
    """Physical specification of the reference coin (€1 defaults).

    Override with per-coin caliper measurements for better scale accuracy.
    Units: ``rim_mm`` and ``diameter_mm`` are in millimetres.
    """

    rim_mm: float = _DEFAULT_RIM_MM
    diameter_mm: float = _DEFAULT_DIAMETER_MM


# Nominal specs for the two coins we actually use as references.
# €1: 23.25 mm diameter, 3.5 mm rim (nickel-brass outer ring, cupronickel core).
# €2: 25.75 mm diameter, ~3.0 mm rim (cupronickel outer ring, nickel-brass core).
# Sources: European Central Bank coin specifications.
COIN_EUR1: CoinSpec = CoinSpec(rim_mm=3.50, diameter_mm=23.25)
COIN_EUR2: CoinSpec = CoinSpec(rim_mm=3.00, diameter_mm=25.75)

_REFERENCE_TO_SPEC: dict[str, CoinSpec] = {
    "coin_eur1": COIN_EUR1,
    "coin_eur2": COIN_EUR2,
}


def coin_spec_for_reference(reference: str) -> CoinSpec:
    """Resolve a ``labels.csv`` ``reference`` value to a :class:`CoinSpec`.

    Empty string or any unknown token falls back to :data:`COIN_EUR1` so the
    pipeline retains its historical default when the column is absent. Known
    tokens: ``coin_eur1``, ``coin_eur2`` (case-insensitive, whitespace trimmed).
    """
    key = (reference or "").strip().lower()
    return _REFERENCE_TO_SPEC.get(key, COIN_EUR1)


# ---------------------------------------------------------------------------
# Ellipse (detected coin shape in pixel space)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Ellipse:
    """An ellipse in pixel coordinates, semi-major axis always >= semi-minor.

    ``a_px >= b_px`` is enforced in ``__post_init__``; if the caller supplies
    ``a_px < b_px`` the axes are swapped and ``theta_rad`` is rotated by pi/2.

    Units: ``cx_px``, ``cy_px``, ``a_px``, ``b_px`` in pixels; ``theta_rad``
    in radians (angle of the semi-major axis from the positive x-axis).
    """

    cx_px: float
    cy_px: float
    a_px: float
    b_px: float
    theta_rad: float

    def __post_init__(self) -> None:
        if self.a_px < self.b_px:
            # Swap axes and rotate angle by 90° to maintain the invariant.
            orig_a = self.a_px
            orig_b = self.b_px
            object.__setattr__(self, "a_px", orig_b)
            object.__setattr__(self, "b_px", orig_a)
            object.__setattr__(self, "theta_rad", self.theta_rad + math.pi / 2.0)
        if self.a_px <= 0 or self.b_px <= 0:
            raise ValueError(f"Ellipse axes must be positive; got a={self.a_px}, b={self.b_px}")

    @property
    def aspect_ratio(self) -> float:
        """Return b_px / a_px (∈ (0, 1]); 1.0 means a perfect circle."""
        return self.b_px / self.a_px


# ---------------------------------------------------------------------------
# Coin detection result (output of stage 2)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class CoinDetection:
    """Result of detecting a single coin candidate in an image.

    ``fit_residual_px`` is the RMS distance from contour points to the fitted
    ellipse (in pixels).  ``score`` ∈ [0, 1] ranks candidates: higher is better.
    ``groove_idx`` is assigned in stage 4 (zone assignment); ``None`` here.
    """

    ellipse: Ellipse
    fit_residual_px: float
    score: float
    groove_idx: int | None = field(default=None)


# ---------------------------------------------------------------------------
# Downstream stage types (declared here so all pipeline stages share one import)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Groove:
    """A longitudinal tread groove identified by stage 3.

    ``axis_p1`` and ``axis_p2`` are (x, y) pixel coordinates of the groove
    centreline's top and bottom endpoints.  ``rib_top_y_mean`` is the mean row
    index of the rib surface on each side of the groove.
    """

    index: int
    axis_p1: tuple[int, int]
    axis_p2: tuple[int, int]
    width_px: float
    rib_top_y_mean: float


@dataclass(frozen=True)
class Scale:
    """mm-per-pixel scale derived from a detected coin ellipse.

    ``residual_px`` is the coin ellipse fit residual; it feeds the uncertainty
    model in stage 4 (plan §4).
    """

    mm_per_px: float
    residual_px: float


@dataclass(frozen=True)
class DepthEstimate:
    """Single-zone tread-depth estimate from stage 6.

    ``depth_mm`` is the pre-clamp depth; ``u_mm`` is one-sigma uncertainty
    before calibration; ``flags`` lists any anomaly codes raised during
    estimation (e.g. ``VALUE_CLAMPED``, ``METHODS_DISAGREE``).
    """

    depth_mm: float
    u_mm: float
    flags: tuple[Flag, ...] = ()


# ---------------------------------------------------------------------------
# Preprocessed image (output of stage 1)
# ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Preprocessed:
    """EXIF-corrected image with a coarse ROI mask.

    All arrays share the same spatial dimensions ``(H, W)``:
    - ``bgr``: dtype uint8, shape (H, W, 3), Blue-Green-Red channel order.
    - ``gray``: dtype uint8, shape (H, W), luminance channel.
    - ``roi_mask``: dtype uint8, shape (H, W), values in {0, 255};
      255 = likely tread region, 0 = background / excluded.

    Failure behaviour: corrupt or missing input raises
    :class:`~rodi.errors.InputQualityError` before this object is created.
    """

    bgr: np.ndarray  # shape (H, W, 3), dtype uint8
    gray: np.ndarray  # shape (H, W), dtype uint8
    roi_mask: np.ndarray  # shape (H, W), dtype uint8, values {0, 255}
