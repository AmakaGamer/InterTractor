"""Stage 7: Aggregator -- orchestrates stages 1-6 to produce one TreadResult per tyre.

Entry point: :func:`measure_tread`.

v1 scope (plan section 2 "Hand-off notes"):
  - Per-image: quality gate -> preprocess -> coin-first ROI (D-033) -> depth.
  - Falls back to the global groove detector when no coin is detected.
  - If no coin found for a zone -> UNMEASURABLE + REFERENCE_NOT_FOUND.
  - Any per-image exception -> ERROR-status zone entry in meta; never raises out.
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
from rodi.tread.groove_roi import groove_from_coin_roi
from rodi.tread.grooves import find_grooves
from rodi.tread.preprocess import preprocess
from rodi.tread.quality import QualityReport, check_image
from rodi.tread.scale import compute_scale
from rodi.tread.types import COIN_EUR2, CoinDetection, CoinSpec, DepthEstimate, Groove, Preprocessed, Scale
from rodi.tread.zones import assign_zones, parse_zone, zone_from_filename

logger = logging.getLogger(__name__)

# Method label stored in every TreadResult produced here.
_METHOD = "coin_reference_v1"

# Confidence formula: confidence = clip(1 - u_mm / U_SCALE, 0.1, 0.99)
# Source: plan section 4. u=0 -> 1.0; u=2 mm -> 0.0; floor 0.1; ceiling 0.99.
_U_SCALE_MM: float = 2.0
_CONF_FLOOR: float = 0.1
_CONF_CEIL: float = 0.99

# Uncertainty threshold below which a measured zone is "OK" vs "LOW_CONFIDENCE".
# Source: plan section 5.
_OK_U_THRESHOLD_MM: float = 0.5

# Floor for the slab width used when matching a coin to a groove axis (fallback path).
# The effective slab is max(_COIN_GROOVE_SLAB_FLOOR_PX, _COIN_GROOVE_SLAB_FRAC * coin.a_px):
# synthetic fixtures (a_px ~= 40) keep the 50-px behaviour; real 12 MP photos
# (a_px ~= 220-300) get a slab of ~160-220 px, matching how far a coin can sit
# off the groove axis once perspective and hand tilt are included.
# Source: plan section 3 step 1 + D-032 (real-photo calibration on data/own/tread/coin_examples).
_COIN_GROOVE_SLAB_FLOOR_PX: float = 50.0
_COIN_GROOVE_SLAB_FRAC: float = 0.75

# Minimum coin score to accept as a groove anchor in the coin-first path.
# Source: D-033 -- scores on 17 real photos range 0.51-0.75; the real coin is
# always above 0.5 but spurious hand/alloy-wheel circles also rank in that band,
# so we trust the detector's score ordering (highest first) and take at most
# two candidates per image (fewer than there are zones; the third is skipped).
_COIN_MIN_SCORE: float = 0.2
_MAX_COINS_PER_IMAGE: int = 2

# ZoneDepth for an unmeasurable zone (helper to keep repetition low).
_ZONES_ALL = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)
_ZONES_LR: tuple[TreadZone, ...] = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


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
    """Map uncertainty to confidence per plan section 4."""
    conf = 1.0 - u_mm / _U_SCALE_MM
    return float(np.clip(conf, _CONF_FLOOR, _CONF_CEIL))


def _zone_status(u_mm: float, flags: list[Flag]) -> Status:
    """Determine OK vs LOW_CONFIDENCE for a measured zone per plan section 5."""
    non_blocking = {FlagCode.DIRTY, FlagCode.WET, FlagCode.NEAR_THRESHOLD, FlagCode.METHODS_DISAGREE}
    has_non_blocking = any(f.code in non_blocking for f in flags)
    if u_mm <= _OK_U_THRESHOLD_MM and not has_non_blocking:
        return Status.OK
    return Status.LOW_CONFIDENCE


# Spread (max-min) across per-image depths for one zone, above which the
# combined result is flagged METHODS_DISAGREE. 1.0 mm matches the partial-
# points boundary: readings that scatter wider than the acceptable error are
# visibly inconsistent and should be verified by the receptionist.
_MULTI_PHOTO_DISAGREE_MM: float = 1.0


def _combine_measured_zone(zone: TreadZone, items: list[ZoneDepth]) -> ZoneDepth:
    """Combine 1+ per-image ZoneDepths for one zone.

    Picks the highest-confidence per-image result as the value (per-image
    confidence already reflects uncertainty from the depth estimator). When
    several shots disagree by more than :data:`_MULTI_PHOTO_DISAGREE_MM`,
    adds a METHODS_DISAGREE flag which forces LOW_CONFIDENCE and
    ``needs_verification``.

    Median voting was tried first and made MAE worse because the 30-degree
    protocol photos produce bad depth estimates that drag the median toward
    over-estimates (D-034 capture note); the face-on coin shots carry the
    good signal and tend to have the highest confidence.
    """
    if len(items) == 1:
        return items[0]
    best = max(items, key=lambda zd: zd.confidence)
    depths = [zd.depth_mm for zd in items if zd.depth_mm is not None]
    flags_dict: dict[tuple[FlagCode, str | None], Flag] = {}
    for f in best.flags:
        flags_dict.setdefault((f.code, f.field), f)
    spread = (max(depths) - min(depths)) if depths else 0.0
    if spread > _MULTI_PHOTO_DISAGREE_MM:
        flags_dict.setdefault(
            (FlagCode.METHODS_DISAGREE, None),
            _flag(
                FlagCode.METHODS_DISAGREE,
                f"per-photo depths spread {spread:.2f} mm across {len(items)} shots",
            ),
        )
    flags = list(flags_dict.values())
    u_mm = best.uncertainty_mm if best.uncertainty_mm is not None else _U_SCALE_MM
    status = _zone_status(u_mm, flags)
    # Never promote a guessed-zone candidate back to OK: the depth may be sharp
    # but the zone label itself is a heuristic, which `_zone_status` cannot see
    # (the "zone guessed" flag has code OTHER, outside its non-blocking set).
    if status is Status.OK and any(item.status is Status.LOW_CONFIDENCE for item in items):
        status = Status.LOW_CONFIDENCE
    return ZoneDepth(
        zone=zone,
        depth_mm=best.depth_mm,
        uncertainty_mm=best.uncertainty_mm,
        confidence=best.confidence,
        status=status,
        flags=flags,
        category=None,
    )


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

    Fallback helper for the global-groove path only. The coin-first path
    (D-033) does not call this.

    Returns None if no coin candidate is close enough to the groove axis.
    """
    groove_x = (groove.axis_p1[0] + groove.axis_p2[0]) / 2.0
    for coin in coins:  # already sorted best-score-first
        slab_px = max(_COIN_GROOVE_SLAB_FLOOR_PX, _COIN_GROOVE_SLAB_FRAC * coin.ellipse.a_px)
        if abs(coin.ellipse.cx_px - groove_x) <= slab_px:
            return coin
    return None


def _coin_zone(cx_px: float, image_width: int) -> TreadZone:
    """Map an x-centre to inner/centre/outer by image thirds (zones.py rule)."""
    third = image_width / 3.0
    if cx_px < third:
        return TreadZone.INNER
    if cx_px < 2.0 * third:
        return TreadZone.CENTRE
    return TreadZone.OUTER


def _select_coins_for_zones(
    coins: list[CoinDetection],
    image_width: int,
) -> dict[TreadZone, CoinDetection]:
    """Pick at most one coin per zone from the detected candidates.

    Input ``coins`` is already sorted by score descending. Greedy left-to-right:
    walk coins highest-score-first; each coin claims the zone its x-centre
    falls into unless that zone is already taken. Coins with score below
    ``_COIN_MIN_SCORE`` are skipped. At most ``_MAX_COINS_PER_IMAGE`` claims
    are made (typical capture protocol: one coin per image; two tolerated).
    """
    out: dict[TreadZone, CoinDetection] = {}
    claimed = 0
    for coin in coins:
        if claimed >= _MAX_COINS_PER_IMAGE:
            break
        if coin.score < _COIN_MIN_SCORE:
            continue
        zone = _coin_zone(coin.ellipse.cx_px, image_width)
        if zone in out:
            continue
        out[zone] = coin
        claimed += 1
    return out


# ---------------------------------------------------------------------------
# Per-image pipeline
# ---------------------------------------------------------------------------


def _measure_from_coin(
    pre: Preprocessed,
    zone: TreadZone,
    coin: CoinDetection,
    coin_spec: CoinSpec,
) -> ZoneDepth:
    """Run coin-first ROI -> scale -> depth for one (zone, coin) pair.

    Isolated so a single-coin failure never affects the other zones.
    """
    try:
        groove = groove_from_coin_roi(pre, coin)
        if groove is None:
            return _unmeasurable_zone(
                zone,
                FlagCode.REFERENCE_NOT_FOUND,
                "coin-first ROI could not find rib surface",
            )
        scale: Scale = compute_scale(coin, coin_spec)
        depth_est: DepthEstimate = estimate_depth(
            coin,
            groove.rib_top_y_mean,
            scale.mm_per_px,
            coin_spec=coin_spec,
        )
        return _measured_zone(zone, depth_est)
    except Exception as exc:
        logger.exception("coin-first depth estimation failed for zone %s: %s", zone, exc)
        return _error_zone(zone, exc)


def _process_one_image(
    path: Path,
    coin_spec: CoinSpec,
    zone_hint: TreadZone | None = None,
) -> dict[TreadZone, ZoneDepth | None]:
    """Run stages 1-6 on one pre-validated (non-blocking) image.

    Primary path (D-033): detect coins; for each accepted coin, build a
    coin-first groove ROI, derive the scale, estimate the depth.

    Fallback path: if no coin is detected, run the global groove detector and
    emit UNMEASURABLE(REFERENCE_NOT_FOUND) per zone (we cannot measure depth
    without a reference scale).

    ``zone_hint`` overrides the image-thirds :func:`_coin_zone` heuristic: when
    the capture flow knows which groove the photo targets (one-photo-per-zone
    protocol), the top-scoring coin is assigned to that zone instead of being
    guessed from its x-centre.

    Returns a dict mapping each zone to a ZoneDepth (measured, unmeasurable, or
    error) or None if the zone was simply absent from the image's groove map.
    The caller is responsible for the quality gate check before calling this.
    """
    pre = preprocess(path)
    image_width = pre.bgr.shape[1]
    coins = detect_coins(pre.bgr, spec=coin_spec)

    # Coin-first path (primary) -- preferred whenever any coin was detected.
    if coins:
        if zone_hint is not None:
            best = next(
                (c for c in coins if c.score >= _COIN_MIN_SCORE),
                None,
            )
            result: dict[TreadZone, ZoneDepth | None] = dict.fromkeys(_ZONES_ALL)
            if best is not None:
                result[zone_hint] = _measure_from_coin(pre, zone_hint, best, coin_spec)
            return result
        zone_to_coin = _select_coins_for_zones(coins, image_width)
        result = {}
        for zone in _ZONES_ALL:
            coin = zone_to_coin.get(zone)
            if coin is None:
                # No coin claimed this zone in this image. Leave as None; the
                # aggregator may fill it from another image.
                result[zone] = None
                continue
            result[zone] = _measure_from_coin(pre, zone, coin, coin_spec)
        return result

    # Fallback: no coin detected at all. Try the global groove detector to at
    # least report which zones had a groove and emit REFERENCE_NOT_FOUND for them.
    grooves = find_grooves(pre)
    zone_map = assign_zones(grooves, image_width) if grooves else {}
    result = {}
    for zone in _ZONES_ALL:
        if zone_map.get(zone) is None:
            result[zone] = None
        else:
            result[zone] = _unmeasurable_zone(
                zone,
                FlagCode.REFERENCE_NOT_FOUND,
                "no coin detected in image",
            )
    return result


# ---------------------------------------------------------------------------
# Quality gate helpers (preserved from the stub)
# ---------------------------------------------------------------------------

_BLOCKING_FLAGS = {FlagCode.UNDEREXPOSED, FlagCode.OVEREXPOSED, FlagCode.LOW_RESOLUTION}
# BLURRY is advisory: the image is passed on, measurement runs, and the flag is
# propagated to the result (see QualityReport.usable + D-034 + robustness-
# uncertainty.md). Rejecting all sub-threshold photos leaves most of our labelled
# set unmeasurable despite each one carrying a usable coin + rib signal.


def _gate_one(path: Path) -> tuple[QualityReport | None, list[Flag]]:
    """Run the quality gate on one image. Decode failure -> OBJECT_NOT_FOUND flag."""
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
# Per-photo zone tags (D-043)
# ---------------------------------------------------------------------------

# Message on a zone whose coin was assigned from its position in the frame
# (no tag from the caller, no filename suffix). The image-thirds guess can put a
# centre-groove coin in "inner"/"outer", so such a reading is never ``ok``.
_ZONE_GUESSED_MSG = (
    "zone guessed from the coin's position in the photo; tag the photo with its groove "
    "(inner/centre/outer, e.g. FL_inner.jpg) to measure it reliably"
)


def _resolve_zone_hints(
    image_list: list[Path],
    zones: Sequence[object] | None,
    zone_hint: TreadZone | None,
) -> tuple[list[TreadZone | None], list[Flag]]:
    """One zone hint per image: ``zones[i]`` > ``zone_hint`` > filename suffix > None (guess).

    A ``zones`` list of the wrong length is ignored as a whole (we cannot tell which
    entry belongs to which photo) and reported with a flag; an unknown entry is None.
    """
    flags: list[Flag] = []
    per_image: list[TreadZone | None] = [None] * len(image_list)
    if zones is not None:
        if len(zones) == len(image_list):
            per_image = [parse_zone(z) for z in zones]
        else:
            flags.append(
                _flag(
                    FlagCode.OTHER,
                    f"{len(zones)} zone tags for {len(image_list)} photos; zone tags ignored",
                    field="zones",
                )
            )
    return [
        hint if hint is not None else (zone_hint if zone_hint is not None else zone_from_filename(path))
        for hint, path in zip(per_image, image_list, strict=True)
    ], flags


def _mark_zone_guessed(zd: ZoneDepth) -> ZoneDepth:
    """A measured zone whose zone came from the image-thirds guess: LOW_CONFIDENCE + flag."""
    return zd.model_copy(
        update={
            "status": Status.LOW_CONFIDENCE,
            "flags": [*zd.flags, _flag(FlagCode.OTHER, _ZONE_GUESSED_MSG, field="zone")],
        }
    )


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def measure_tread(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
    coin_spec: CoinSpec | None = None,
    zone_hint: TreadZone | None = None,
    zones: Sequence[TreadZone | str | None] | None = None,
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
        Physical coin specification (default: €2 nominal, the capture-protocol coin).
    zone_hint:
        One zone for every image (the eval's one-row-per-zone calls).
    zones:
        One zone per image, parallel to ``images`` (``None`` = unknown). Wins over
        ``zone_hint``; a list of the wrong length is ignored with a flag. Images
        without a tag fall back to the filename suffix (``FL_inner.jpg``), then to
        the image-thirds guess, which makes that zone ``low_confidence``.

    Returns
    -------
    TreadResult
        Always a valid Pydantic model.  ``status=UNMEASURABLE`` when no zone can
        be measured; ``status=OK`` or ``LOW_CONFIDENCE`` when at least one zone
        is measured and the per-tyre _derive invariants hold.
    """
    image_list = list(images)
    logger.debug("measure_tread: element_id=%r images=%d", element_id, len(image_list))

    spec = coin_spec if coin_spec is not None else COIN_EUR2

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

    hints, hint_flags = _resolve_zone_hints(image_list, zones, zone_hint)
    agg_flags = _aggregate_flags([hint_flags, *flags_per_image])
    source_files = [p.name for p in image_list]

    # --- per-image pipeline ---
    # For each zone we gather every measured ZoneDepth across all usable images
    # (``zone_measured``), plus one fallback ZoneDepth for the zones that only
    # ever produced an unmeasurable result (``zone_fallback``). When several
    # images measured the same zone, the aggregator picks the median depth and
    # flags disagreement -- a single bad shot can no longer dominate the result.
    zone_measured: dict[TreadZone, list[ZoneDepth]] = {z: [] for z in _ZONES_ALL}
    zone_fallback: dict[TreadZone, ZoneDepth | None] = dict.fromkeys(_ZONES_ALL)

    def _record_fallback(zone: TreadZone, zd: ZoneDepth) -> None:
        if zone_fallback[zone] is None:
            zone_fallback[zone] = zd

    for path, report, img_flags, hint in zip(image_list, reports, flags_per_image, hints, strict=True):
        # Skip images that failed the quality gate with blocking flags.
        if report is None or not report.usable:
            blocking = [f for f in img_flags if f.code in _BLOCKING_FLAGS]
            if report is None:
                # Decode failure -- record a fallback UNMEASURABLE per zone.
                for zone in _ZONES_ALL:
                    _record_fallback(zone, _unmeasurable_zone(zone, FlagCode.OBJECT_NOT_FOUND, path.name))
            else:
                flag_code = blocking[0].code if blocking else FlagCode.OTHER
                msg = f"quality gate: {blocking[0].message if blocking else 'blocked'}"
                for zone in _ZONES_ALL:
                    _record_fallback(zone, _unmeasurable_zone(zone, flag_code, msg))
            continue

        try:
            per_zone = _process_one_image(path, spec, zone_hint=hint)
        except Exception as exc:
            logger.exception("unexpected error processing %s: %s", path.name, exc)
            for zone in _ZONES_ALL:
                _record_fallback(zone, _error_zone(zone, exc))
            continue

        for zone in _ZONES_ALL:
            candidate: ZoneDepth | None = per_zone.get(zone)
            if candidate is None:
                continue
            if candidate.measured:
                if hint is None:
                    candidate = _mark_zone_guessed(candidate)
                zone_measured[zone].append(candidate)
            else:
                _record_fallback(zone, candidate)

    zone_best: dict[TreadZone, ZoneDepth | None] = {}
    for zone in _ZONES_ALL:
        measured = zone_measured[zone]
        if measured:
            zone_best[zone] = _combine_measured_zone(zone, measured)
        else:
            zone_best[zone] = zone_fallback[zone]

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

    # At least one zone is measured -- build a full TreadResult.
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
