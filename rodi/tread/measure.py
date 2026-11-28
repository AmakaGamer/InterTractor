"""Stage 7: Aggregator — orchestrates stages 1-6 to produce one TreadResult per tyre.

Entry point: :func:`measure_tread`.

v1 scope (plan §2 "Hand-off notes"):
  - Per-image: quality gate → preprocess → grooves → zone assignment.
  - If a coin is detected AND sits inside a zoned groove slab → scale + depth.
  - If no coin found for a zone → UNMEASURABLE + REFERENCE_NOT_FOUND.
  - Any per-image exception → ERROR-status zone entry in meta; never raises out.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

import numpy as np

from rodi.contracts import (
    Flag,
    FlagCode,
    Meta,
    Origin,
    Status,
    TreadResult,
    TreadZone,
    TyrePosition,
    ZoneDepth,
)
from rodi.errors import InputQualityError
from rodi.tread.coin import detect_coins
from rodi.tread.depth import estimate_depth
from rodi.tread.grooves import find_grooves
from rodi.tread.preprocess import preprocess
from rodi.tread.quality import QualityReport, check_image
from rodi.tread.scale import compute_scale
from rodi.tread.types import CoinDetection, CoinSpec, DepthEstimate, Groove, Scale
from rodi.tread.zones import assign_zones

logger = logging.getLogger(__name__)

# Method label stored in every TreadResult produced here.
_METHOD = "coin_reference_v1"

# Confidence formula: confidence = clip(1 - u_mm / U_SCALE, 0.1, 0.99)
# Source: plan §4. u=0 → 1.0; u=2 mm → 0.0; floor 0.1; ceiling 0.99.
_U_SCALE_MM: float = 2.0
_CONF_FLOOR: float = 0.1
_CONF_CEIL: float = 0.99

# Uncertainty threshold below which a measured zone is "OK" vs "LOW_CONFIDENCE".
# Source: plan §5.
_OK_U_THRESHOLD_MM: float = 0.5

# How far a coin's x-centre can stray from a groove axis and still be assigned.
# Source: plan §3 step 1 "within a rectangular slab around the groove axis".
_COIN_GROOVE_SLAB_PX: float = 50.0

# ZoneDepth for an unmeasurable zone (helper to keep repetition low).
_ZONES_ALL = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


def _flag(code: FlagCode, message: str, field: str | None = None) -> Flag:
    return Flag(code=code, message=message, field=field)


def _unmeasurable_zone(zone: TreadZone, reason_flag: FlagCode, msg: str) -> ZoneDepth:
    """Return a ZoneDepth with status=UNMEASURABLE and one flag."""
    return ZoneDepth(
        zone=zone,
        depth_mm=None,
        uncertainty_mm=None,
        confidence=0.0,
        status=Status.UNMEASURABLE,
        flags=[_flag(reason_flag, msg)],
        category=None,
    )


def _error_zone(zone: TreadZone, exc: Exception) -> ZoneDepth:
    """Return a ZoneDepth with status=ERROR for an unexpected exception."""
    return ZoneDepth(
        zone=zone,
        depth_mm=None,
        uncertainty_mm=None,
        confidence=0.0,
        status=Status.ERROR,
        flags=[_flag(FlagCode.OTHER, f"exception {type(exc).__name__}: {exc}")],
        category=None,
    )


def _confidence_from_u(u_mm: float) -> float:
    """Map uncertainty to confidence per plan §4."""
    conf = 1.0 - u_mm / _U_SCALE_MM
    return float(np.clip(conf, _CONF_FLOOR, _CONF_CEIL))


def _zone_status(u_mm: float, flags: list[Flag]) -> Status:
    """Determine OK vs LOW_CONFIDENCE for a measured zone per plan §5."""
    non_blocking = {FlagCode.DIRTY, FlagCode.WET, FlagCode.NEAR_THRESHOLD, FlagCode.METHODS_DISAGREE}
    has_non_blocking = any(f.code in non_blocking for f in flags)
    if u_mm <= _OK_U_THRESHOLD_MM and not has_non_blocking:
        return Status.OK
    return Status.LOW_CONFIDENCE


def _measured_zone(zone: TreadZone, estimate: DepthEstimate) -> ZoneDepth:
    """Build a ZoneDepth from a DepthEstimate."""
    flags = list(estimate.flags)
    status = _zone_status(estimate.u_mm, flags)
    conf = _confidence_from_u(estimate.u_mm)
    return ZoneDepth(
        zone=zone,
        depth_mm=estimate.depth_mm,
        uncertainty_mm=estimate.u_mm,
        confidence=conf,
        status=status,
        flags=flags,
        category=None,
    )


def _find_coin_for_groove(
    coins: list[CoinDetection],
    groove: Groove,
) -> CoinDetection | None:
    """Return the highest-scoring coin whose x-centre is within the groove slab.

    Returns None if no coin candidate is close enough to the groove axis.
    """
    groove_x = (groove.axis_p1[0] + groove.axis_p2[0]) / 2.0
    best: CoinDetection | None = None
    for coin in coins:  # already sorted best-score-first
        cx = coin.ellipse.cx_px
        if abs(cx - groove_x) <= _COIN_GROOVE_SLAB_PX:
            best = coin
            break  # list is score-sorted; take first match
    return best


# ---------------------------------------------------------------------------
# Per-image pipeline
# ---------------------------------------------------------------------------


def _process_one_image(
    path: Path,
    coin_spec: CoinSpec,
) -> dict[TreadZone, ZoneDepth | None]:
    """Run stages 1-5 on one pre-validated (non-blocking) image.

    Returns a dict mapping each zone to a ZoneDepth (measured, unmeasurable, or
    error) or None if the zone was simply absent from the image's groove map.
    The caller is responsible for the quality gate check before calling this.
    """
    pre = preprocess(path)
    grooves = find_grooves(pre)
    image_width = pre.bgr.shape[1]
    zone_map = assign_zones(grooves, image_width) if grooves else {}
    coins = detect_coins(pre.bgr, spec=coin_spec)

    result: dict[TreadZone, ZoneDepth | None] = {}

    for zone in _ZONES_ALL:
        groove: Groove | None = zone_map.get(zone)
        if groove is None:
            # No groove assigned for this zone in this image.
            result[zone] = None
            continue

        coin = _find_coin_for_groove(coins, groove)
        if coin is None:
            result[zone] = _unmeasurable_zone(zone, FlagCode.REFERENCE_NOT_FOUND, "no coin in groove slab")
            continue

        try:
            scale: Scale = compute_scale(coin, coin_spec)
            depth_est: DepthEstimate = estimate_depth(
                coin,
                groove.rib_top_y_mean,
                scale.mm_per_px,
                coin_spec=coin_spec,
            )
            result[zone] = _measured_zone(zone, depth_est)
        except Exception as exc:
            logger.exception("depth estimation failed for zone %s: %s", zone, exc)
            result[zone] = _error_zone(zone, exc)

    return result


# ---------------------------------------------------------------------------
# Quality gate helpers (preserved from the stub)
# ---------------------------------------------------------------------------

_BLOCKING_FLAGS = {FlagCode.BLURRY, FlagCode.UNDEREXPOSED, FlagCode.OVEREXPOSED, FlagCode.LOW_RESOLUTION}


def _gate_one(path: Path) -> tuple[QualityReport | None, list[Flag]]:
    """Run the quality gate on one image. Decode failure → OBJECT_NOT_FOUND flag."""
    try:
        report = check_image(path)
    except InputQualityError as exc:
        return None, [Flag(code=FlagCode.OBJECT_NOT_FOUND, message=str(exc), field=path.name)]
    return report, list(report.flags)


def _aggregate_flags(flags_per_image: list[list[Flag]]) -> list[Flag]:
    """Deduplicate by (code, field) preserving first-seen order."""
    seen: set[tuple[FlagCode, str | None]] = set()
    out: list[Flag] = []
    for flags in flags_per_image:
        for f in flags:
            key = (f.code, f.field)
            if key not in seen:
                seen.add(key)
                out.append(f)
    return out


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def measure_tread(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
    coin_spec: CoinSpec | None = None,
) -> TreadResult:
    """End-to-end L3 pipeline for one tyre; never raises.

    Parameters
    ----------
    images:
        One or more paths to tyre-tread photographs.
    element_id:
        Stable identifier for this tyre element (e.g. ``"tyre_FL"``).
    position:
        Optional tyre position on the vehicle.
    coin_spec:
        Physical coin specification (default: €1 nominal dimensions).

    Returns
    -------
    TreadResult
        Always a valid Pydantic model.  ``status=UNMEASURABLE`` when no zone can
        be measured; ``status=OK`` or ``LOW_CONFIDENCE`` when at least one zone
        is measured and the per-tyre _derive invariants hold.
    """
    image_list = list(images)
    logger.debug("measure_tread: element_id=%r images=%d", element_id, len(image_list))

    spec = coin_spec if coin_spec is not None else CoinSpec()

    # --- empty input ---
    if not image_list:
        empty_zones = [
            _unmeasurable_zone(z, FlagCode.OBJECT_NOT_FOUND, "no images provided") for z in _ZONES_ALL
        ]
        return TreadResult(
            element_id=element_id,
            level=3,
            position=position,
            status=Status.UNMEASURABLE,
            confidence=0.0,
            needs_verification=True,
            flags=[f for z in empty_zones for f in z.flags],
            reason="no images provided",
            origin=Origin.AUTO,
            meta=Meta(method=_METHOD),
            zones=empty_zones,
            source_files=[],
        )

    # --- quality gate pass ---
    flags_per_image: list[list[Flag]] = []
    reports: list[QualityReport | None] = []
    for path in image_list:
        report, flags = _gate_one(path)
        flags_per_image.append(flags)
        reports.append(report)

    agg_flags = _aggregate_flags(flags_per_image)
    source_files = [p.name for p in image_list]

    # --- per-image pipeline ---
    # For each zone we accumulate the best ZoneDepth across all usable images.
    # Priority: measured (OK/LOW_CONFIDENCE) > unmeasurable > None.
    zone_best: dict[TreadZone, ZoneDepth | None] = dict.fromkeys(_ZONES_ALL)

    for path, report, img_flags in zip(image_list, reports, flags_per_image, strict=True):
        # Skip images that failed the quality gate with blocking flags.
        if report is None or not report.usable:
            blocking = [f for f in img_flags if f.code in _BLOCKING_FLAGS]
            if report is None:
                # Decode failure — all zones get UNMEASURABLE for this image but
                # don't overwrite a better result from another image.
                for zone in _ZONES_ALL:
                    if zone_best[zone] is None:
                        zone_best[zone] = _unmeasurable_zone(zone, FlagCode.OBJECT_NOT_FOUND, path.name)
            else:
                # Blocking quality flags — propagate first blocking flag per zone.
                for zone in _ZONES_ALL:
                    if zone_best[zone] is None or not zone_best[zone].measured:  # type: ignore[union-attr]
                        flag_code = blocking[0].code if blocking else FlagCode.OTHER
                        zone_best[zone] = _unmeasurable_zone(
                            zone, flag_code, f"quality gate: {blocking[0].message if blocking else 'blocked'}"
                        )
            continue

        try:
            per_zone = _process_one_image(path, spec)
        except Exception as exc:
            logger.exception("unexpected error processing %s: %s", path.name, exc)
            for zone in _ZONES_ALL:
                if zone_best[zone] is None:
                    zone_best[zone] = _error_zone(zone, exc)
            continue

        # Merge: a measured result overwrites unmeasurable; unmeasurable fills None.
        for zone in _ZONES_ALL:
            candidate: ZoneDepth | None = per_zone.get(zone)
            current: ZoneDepth | None = zone_best[zone]
            if candidate is None:
                # This image had no groove for this zone; don't downgrade.
                continue
            if current is None or (not current.measured and candidate is not None and candidate.measured):
                zone_best[zone] = candidate

    # --- build final zones list ---
    final_zones: list[ZoneDepth] = []
    for zone in _ZONES_ALL:
        zd = zone_best[zone]
        if zd is None:
            final_zones.append(
                _unmeasurable_zone(zone, FlagCode.REFERENCE_NOT_FOUND, "no images covered this zone")
            )
        else:
            final_zones.append(zd)

    # --- determine overall status and reason ---
    any_measured = any(z.measured for z in final_zones)
    all_unmeasurable = all(z.status in (Status.UNMEASURABLE, Status.ERROR) for z in final_zones)

    if all_unmeasurable:
        # Collect all zone flags into the top-level flags (deduped with image flags).
        zone_flags = [f for z in final_zones for f in z.flags]
        all_flags = _aggregate_flags([agg_flags, zone_flags])
        # Pick a reason that tells the receptionist what to do next.
        any_usable = any(r is not None and r.usable for r in reports)
        if not any_usable:
            reason = "no usable photos (all images blocked by quality gate)"
        elif all(any(f.code is FlagCode.REFERENCE_NOT_FOUND for f in z.flags) for z in final_zones):
            reason = "reference not found in any image"
        else:
            reason = "no zone could be measured"
        return TreadResult(
            element_id=element_id,
            level=3,
            position=position,
            status=Status.UNMEASURABLE,
            confidence=0.0,
            needs_verification=True,
            flags=all_flags,
            reason=reason,
            origin=Origin.AUTO,
            meta=Meta(method=_METHOD),
            zones=final_zones,
            source_files=source_files,
        )

    # At least one zone is measured — build a full TreadResult.
    # needs_verification: required when any zone is not OK or any zone is near threshold.
    needs_v = any(not z.measured or z.status is not Status.OK or z.near_threshold for z in final_zones)

    # Overall status: OK iff all zones OK; else LOW_CONFIDENCE (at least one measured).
    if any_measured and all(z.status is Status.OK for z in final_zones):
        overall_status = Status.OK
    else:
        overall_status = Status.LOW_CONFIDENCE

    # Aggregate confidence: mean of measured zones; fall back to 0.1.
    measured_confs = [z.confidence for z in final_zones if z.measured]
    overall_conf = float(np.mean(measured_confs)) if measured_confs else _CONF_FLOOR
    overall_conf = float(np.clip(overall_conf, _CONF_FLOOR, _CONF_CEIL))

    all_flags_full = _aggregate_flags([agg_flags, [f for z in final_zones for f in z.flags]])

    return TreadResult(
        element_id=element_id,
        level=3,
        position=position,
        status=overall_status,
        confidence=overall_conf,
        needs_verification=needs_v,
        flags=all_flags_full,
        reason=None,
        origin=Origin.AUTO,
        meta=Meta(method=_METHOD),
        zones=final_zones,
        source_files=source_files,
    )
