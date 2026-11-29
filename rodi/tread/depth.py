"""Stage-6 depth estimator: visible-disc model from one coin detection.

Pure, side-effect-free. Converts a detected coin ellipse + the rib-top row + the
mm/px scale into a single-zone :class:`~rodi.tread.types.DepthEstimate`. Zone
assignment (stage 4), scale derivation (stage 5) and per-tyre aggregation
(stage 7) live in sibling modules.

Method (plan .work/plans/l3_diameter_formula.md): the coin stands edge-down in the
groove with its **face toward the camera**, so the whole disc is visible above the
tread surface. The visible height above the rib is ``band_mm = (rib_top_y -
coin_top_y) * mm_per_px``; the groove depth is ``coin_diameter_mm - band_mm``.
Max measurable depth is therefore ``coin_diameter_mm`` (~25.75 mm for €2, 23.25 mm
for €1), well above any real tread depth.
"""

from __future__ import annotations

import logging
import math

from rodi.contracts import Flag, FlagCode, clamp_depth
from rodi.tread.types import CoinDetection, CoinSpec, DepthEstimate

logger = logging.getLogger(__name__)

# One-sigma rounding floor: never report a smaller uncertainty than the contract
# depth resolution (0.1 mm), so confidence intervals stay honest.
_U_FLOOR_MM: float = 0.1
_DEFAULT_COIN_SPEC = CoinSpec()


def estimate_depth(
    coin: CoinDetection,
    rib_top_y_px: float,
    mm_per_px: float,
    *,
    coin_spec: CoinSpec = _DEFAULT_COIN_SPEC,
) -> DepthEstimate:
    """Estimate groove depth from one coin ellipse and the rib-top row.

    Parameters
    ----------
    coin:
        Detected coin ellipse (from stage 2); ``coin.ellipse.a_px/b_px`` in
        pixels, ``fit_residual_px`` the RMS residual of the ellipse fit.
    rib_top_y_px:
        y coordinate (pixels) of the rib (tread) surface along the groove axis.
    mm_per_px:
        Scale derived from the coin's measured diameter. Must be > 0.
    coin_spec:
        Physical coin spec (default €1); ``diameter_mm`` sets the maximum measurable
        depth. ``rim_mm`` is unused by this estimator (kept on the spec for callers
        that still need the rim height for other calculations).

    Returns
    -------
    DepthEstimate
        ``depth_mm`` clamped to the contract's plausible range; ``u_mm`` is one
        sigma (always > 0); ``flags`` may include ``VALUE_CLAMPED``. Never raises.
    """
    if mm_per_px <= 0.0:
        logger.warning("estimate_depth: invalid mm_per_px=%r; returning clamped zero", mm_per_px)
        return DepthEstimate(
            depth_mm=0.0,
            u_mm=_U_FLOOR_MM,
            flags=(Flag(code=FlagCode.VALUE_CLAMPED, message="invalid mm_per_px", field="depth_mm"),),
        )

    coin_top_y_px = coin.ellipse.cy_px - coin.ellipse.b_px
    band_px_signed = rib_top_y_px - coin_top_y_px
    band_px = max(0.0, band_px_signed)
    band_mm = band_px * mm_per_px
    depth_raw_mm = coin_spec.diameter_mm - band_mm

    depth_mm, clamp_flag = clamp_depth(depth_raw_mm)
    flags_list: list[Flag] = [clamp_flag] if clamp_flag is not None else []

    # Silent-clamp guard 1: band_px went to 0 because the rib row sits above the
    # coin top. Physically impossible (the coin stands in the groove, the rib must
    # be below its top). The raw depth silently maxed out at diameter_mm; flag.
    # If the coin also looks nearly circular (aspect >= 0.95) the root cause is
    # near-top-down framing without enough groove-axis offset.
    if band_px_signed < 0.0:
        if coin.ellipse.aspect_ratio >= 0.95:
            msg = (
                f"band negative ({band_px_signed:.1f} px); coin aspect="
                f"{coin.ellipse.aspect_ratio:.2f} (near-top-down) - "
                "rib row above coin top, geometry suspect"
            )
        else:
            msg = f"band negative ({band_px_signed:.1f} px); rib row above coin top"
        flags_list.append(Flag(code=FlagCode.VALUE_CLAMPED, message=msg, field="depth_mm"))

    # Silent-clamp guard 2: band_mm exceeds diameter_mm, so the raw depth is negative
    # and got clamped to 0. Means either rib_top_y detection is way off, or the coin
    # is buried deeper than its diameter (unphysical for real tread).
    if band_mm > coin_spec.diameter_mm:
        msg = (
            f"band_mm={band_mm:.1f} exceeds coin diameter {coin_spec.diameter_mm:.1f}; "
            "rib detection or coin scale likely wrong"
        )
        flags_list.append(Flag(code=FlagCode.VALUE_CLAMPED, message=msg, field="depth_mm"))

    flags: tuple[Flag, ...] = tuple(flags_list)

    u_scale = (coin.fit_residual_px / coin.ellipse.a_px) * max(depth_raw_mm, _U_FLOOR_MM)
    u_mm = math.sqrt(u_scale * u_scale + _U_FLOOR_MM * _U_FLOOR_MM)

    logger.debug(
        "estimate_depth: band_px=%.2f band_mm=%.3f raw=%.3f -> depth=%.3f u=%.3f flags=%d",
        band_px,
        band_mm,
        depth_raw_mm,
        depth_mm,
        u_mm,
        len(flags),
    )
    return DepthEstimate(depth_mm=depth_mm, u_mm=u_mm, flags=flags)
