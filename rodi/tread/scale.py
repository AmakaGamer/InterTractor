"""Stage-5 scale estimator: derive mm-per-pixel from a detected coin ellipse.

The only public entry point is :func:`compute_scale`.

Units
-----
- Input ``CoinDetection.ellipse.a_px`` in pixels (semi-major axis).
- Input ``CoinSpec.diameter_mm`` in millimetres (physical coin diameter).
- Output ``Scale.mm_per_px`` in mm/px; ``Scale.residual_px`` in pixels.

Failure behaviour
-----------------
Raises :class:`ValueError` when ``a_px <= 0`` or ``coin.diameter_mm <= 0``.
A ``fit_residual_px <= 0`` from the upstream detector is floored to ``1e-6``
(the caller decides whether to flag it; this stage never raises for that case).
"""

from __future__ import annotations

import logging

from rodi.tread.types import CoinDetection, CoinSpec, Scale

logger = logging.getLogger(__name__)

# Minimum residual floor to guarantee Scale.residual_px is strictly positive.
# Source: coin detector guarantees > 0 in practice, but defence-in-depth.
_RESIDUAL_FLOOR_PX: float = 1e-6


def compute_scale(detection: CoinDetection, coin: CoinSpec) -> Scale:
    """Return the mm-per-pixel scale for one detected coin.

    Parameters
    ----------
    detection:
        Output of stage 2 for a single coin candidate.
    coin:
        Physical coin specification (diameter in mm).

    Returns
    -------
    Scale
        ``mm_per_px = coin.diameter_mm / (2 * detection.ellipse.a_px)``.
        ``residual_px`` is propagated from the ellipse fit; floored to
        ``1e-6`` if the upstream value is non-positive.

    Raises
    ------
    ValueError
        When ``detection.ellipse.a_px <= 0`` or ``coin.diameter_mm <= 0``.
        The aggregator (stage 7) catches this and emits the appropriate flag.
    """
    a_px: float = detection.ellipse.a_px
    diameter_mm: float = coin.diameter_mm

    if a_px <= 0:
        raise ValueError(f"a_px must be positive; got {a_px}")
    if diameter_mm <= 0:
        raise ValueError(f"coin.diameter_mm must be positive; got {diameter_mm}")

    mm_per_px: float = diameter_mm / (2.0 * a_px)

    raw_residual: float = detection.fit_residual_px
    residual_px: float = raw_residual if raw_residual > 0.0 else _RESIDUAL_FLOOR_PX

    logger.debug(
        "compute_scale: a_px=%.3f diameter_mm=%.3f → mm_per_px=%.6f residual_px=%.6f",
        a_px,
        diameter_mm,
        mm_per_px,
        residual_px,
    )

    return Scale(mm_per_px=mm_per_px, residual_px=residual_px)
