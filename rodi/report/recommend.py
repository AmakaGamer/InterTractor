"""Pure axle recommendation logic for the L4 customer report (no I/O, no language except ``reason_es``).

Rules (human-approved, see .work/plans/C-m2-l4-report.md): the worst tyre of an axle decides; any action other
than NONE names both tyres of the axle (replace in pairs); anything doubtful sets ``needs_verification``.
"""

from __future__ import annotations

import enum
import logging
from collections.abc import Iterable

from rodi.contracts import (
    AXLE_OF,
    Axle,
    AxleAction,
    AxleRecommendation,
    FlagCode,
    Inspection,
    Origin,
    Status,
    TreadCategory,
    TreadResult,
    TyreInspection,
    TyrePosition,
    WearPattern,
    tread_category,
)

logger = logging.getLogger(__name__)

# Confidence below this is "Por verificar" in the customer report (same band as viewmodel; a guess to be
# revisited with B's calibration).
LOW_CONFIDENCE_BELOW = 0.5
# Tyre age from which a professional check is advised: common manufacturer/industry guidance (about 6 years);
# advice only, not a legal rule (plan "Tyre age").
OLD_TYRE_YEARS = 6.0

_UNUSABLE_STATUSES = (Status.UNMEASURABLE, Status.ERROR)

AXLE_POSITIONS: dict[Axle, tuple[TyrePosition, TyrePosition]] = {
    Axle.FRONT: (TyrePosition.FL, TyrePosition.FR),
    Axle.REAR: (TyrePosition.RL, TyrePosition.RR),
}

_SEVERITY: dict[TreadCategory, int] = {
    TreadCategory.OK: 0,
    TreadCategory.PLAN: 1,
    TreadCategory.CHANGE: 2,
    TreadCategory.ILLEGAL: 3,
}
_ACTION: dict[TreadCategory, AxleAction] = {
    TreadCategory.OK: AxleAction.NONE,
    TreadCategory.PLAN: AxleAction.PLAN,
    TreadCategory.CHANGE: AxleAction.REPLACE,
    TreadCategory.ILLEGAL: AxleAction.REPLACE_NOW,
}
_AXLE_ES = {Axle.FRONT: "delantero", Axle.REAR: "trasero"}
_ACTION_ES = {
    AxleAction.PLAN: "Conviene planificar el cambio de los dos neumáticos del eje {axle}",
    AxleAction.REPLACE: "Se recomienda cambiar los dos neumáticos del eje {axle}",
    AxleAction.REPLACE_NOW: "Hay que cambiar ya los dos neumáticos del eje {axle}",
}


class WearAdvice(enum.StrEnum):
    """Language-free key for the uneven-wear note (phrased by the view-model as a possibility)."""

    NONE = "none"
    ALIGNMENT = "alignment"  # inner or outer edge
    LOW_PRESSURE = "low_pressure"  # both edges
    HIGH_PRESSURE = "high_pressure"  # centre


class AgeAdvice(enum.StrEnum):
    OK = "ok"
    OLD = "old"  # age >= OLD_TYRE_YEARS
    UNKNOWN = "unknown"  # date not readable


_WEAR_ADVICE: dict[WearPattern, WearAdvice] = {
    WearPattern.EVEN: WearAdvice.NONE,
    WearPattern.UNKNOWN: WearAdvice.NONE,
    WearPattern.INNER_EDGE: WearAdvice.ALIGNMENT,
    WearPattern.OUTER_EDGE: WearAdvice.ALIGNMENT,
    WearPattern.BOTH_EDGES: WearAdvice.LOW_PRESSURE,
    WearPattern.CENTRE: WearAdvice.HIGH_PRESSURE,
}


def is_mock(tyre: TyreInspection) -> bool:
    """True if any part of the tyre is placeholder data (``origin=MOCK`` or flag ``MOCK_DATA``)."""
    for part in (tyre.sidewall, tyre.tread):
        if part is None:
            continue
        if part.origin is Origin.MOCK or any(f.code is FlagCode.MOCK_DATA for f in part.flags):
            return True
        if isinstance(part, TreadResult) and any(
            f.code is FlagCode.MOCK_DATA for z in part.zones for f in z.flags
        ):
            return True
    return False


def inspection_has_mock(inspection: Inspection) -> bool:
    return any(is_mock(t) for t in inspection.tyres)


def tyre_category(tread: TreadResult | None) -> tuple[TreadCategory | None, bool]:
    """(category, incomplete). ``incomplete`` = category derived from a partially measured tyre.

    ``(None, False)`` means unmeasurable: no tread, or no measured zone.
    """
    if tread is None or tread.min_mm is None:
        return None, False
    if tread.category is not None:
        return tread.category, False
    return tread_category(tread.min_mm), True


def wear_advice(tread: TreadResult | None) -> WearAdvice:
    return WearAdvice.NONE if tread is None else _WEAR_ADVICE[tread.wear]


def age_advice(tyre: TyreInspection) -> AgeAdvice:
    """Age advice from the sidewall DOT; unknown if there is no readable date."""
    sidewall = tyre.sidewall
    if sidewall is None or sidewall.status in _UNUSABLE_STATUSES or sidewall.spec is None:
        return AgeAdvice.UNKNOWN
    if sidewall.spec.dot is None:
        return AgeAdvice.UNKNOWN
    age = sidewall.spec.dot.age_years
    if age is None:
        return AgeAdvice.UNKNOWN
    return AgeAdvice.OLD if age >= OLD_TYRE_YEARS else AgeAdvice.OK


def _tyre_doubtful(tyre: TyreInspection, incomplete: bool) -> bool:
    tread = tyre.tread
    if tread is None:
        return True
    if (
        incomplete
        or tread.needs_verification
        or tread.status is not Status.OK
        or tread.confidence < LOW_CONFIDENCE_BELOW
        or any(z.near_threshold or z.status is Status.LOW_CONFIDENCE for z in tread.zones)
    ):
        return True
    return is_mock(tyre)


def _axle_recommendation(axle: Axle, by_position: dict[TyrePosition, TyreInspection]) -> AxleRecommendation:
    pair = AXLE_POSITIONS[axle]
    axle_es = _AXLE_ES[axle]
    worst: TreadCategory | None = None
    doubtful = False
    unmeasured: list[TyrePosition] = []
    for position in pair:
        tyre = by_position.get(position)
        category, incomplete = tyre_category(tyre.tread if tyre else None)
        if tyre is None or category is None:
            unmeasured.append(position)
            doubtful = True
            continue
        doubtful = _tyre_doubtful(tyre, incomplete) or doubtful
        if worst is None or _SEVERITY[category] > _SEVERITY[worst]:
            worst = category
    if worst is None:
        return AxleRecommendation(
            axle=axle,
            action=AxleAction.NONE,
            reason_es=f"No se ha podido medir ningún neumático del eje {axle_es}; hay que revisarlo en el taller.",
            needs_verification=True,
        )
    action = _ACTION[worst]
    if action is AxleAction.NONE:
        reason = (
            f"Los neumáticos medidos del eje {axle_es} están en buen estado."
            if unmeasured
            else f"Los neumáticos del eje {axle_es} están en buen estado."
        )
        positions: list[TyrePosition] = []
    else:
        reason = _ACTION_ES[action].format(axle=axle_es) + ", aunque solo uno esté más gastado."
        positions = list(pair)
    if unmeasured:
        names = " y ".join(p.value for p in unmeasured)
        reason += f" Falta medir el neumático {names}; hay que verificarlo."
    return AxleRecommendation(
        axle=axle, action=action, reason_es=reason, positions=positions, needs_verification=doubtful
    )


def recommend(inspection: Inspection) -> list[AxleRecommendation]:
    """One recommendation per axle (front, rear). SPARE is ignored. Never raises on missing data."""
    by_position: dict[TyrePosition, TyreInspection] = {
        t.position: t for t in inspection.tyres if AXLE_OF[t.position] is not None
    }
    return [_axle_recommendation(axle, by_position) for axle in (Axle.FRONT, Axle.REAR)]


def tyres_with_wear_advice(tyres: Iterable[TyreInspection]) -> dict[TyrePosition, WearAdvice]:
    """Positions whose wear pattern deserves a note (SPARE included: advice only, no axle action)."""
    result = {t.position: wear_advice(t.tread) for t in tyres}
    return {p: a for p, a in result.items() if a is not WearAdvice.NONE}
