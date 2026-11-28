"""Status and confidence policy for the L1 parser (plan section 4). All numbers are guesses to tune on data.

Pure functions over the values the parser decided on and the flags it collected: confidence is computed from
evidence (per-field factors combined by min and a missing-field penalty), never a single constant.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Final

from rodi.contracts import Flag, FlagCode
from rodi.tyre.dot import BASE_CONFIDENCE as BASE_CLEAN  # strict, table-validated read (guess)
from rodi.tyre.normalize import OCR_CONFIDENCE_FACTOR as OCR_FACTOR  # per OCR correction in one field (guess)

AMBIGUOUS_FACTOR: Final[float] = 0.5  # field (or whole read) flagged PARSE_AMBIGUOUS (guess)
FORMAT_FACTOR: Final[float] = 0.95  # missing slash / compact size: width and aspect (guess)
MISSING_PENALTY: Final[float] = 0.15  # per missing or out-of-range core field (guess)
DEFAULT_CLASS_CONFIDENCE: Final[float] = (
    0.9  # PASSENGER assumed when the string has no class evidence (guess)
)
OK_MIN_CONFIDENCE: Final[float] = 0.85  # guess, tune on data

# Contract bounds (rodi.contracts.TyreSpec): out-of-range reads become None + OUT_OF_RANGE, never clamped.
WIDTH_RANGE_MM: Final[tuple[int, int]] = (95, 455)
ASPECT_RANGE: Final[tuple[int, int]] = (20, 110)
RIM_RANGE_IN: Final[tuple[float, float]] = (8.0, 30.0)
LOAD_INDEX_CONTRACT_MAX: Final[int] = 279
SIZE_STEP: Final[int] = (
    5  # widths and aspects are multiples of 5; others are probably a digit error (plan 4.2)
)

BLOCKING_FLAGS: Final[frozenset[FlagCode]] = frozenset(
    {
        FlagCode.OCR_CORRECTION,
        FlagCode.PARSE_AMBIGUOUS,
        FlagCode.DOT_AMBIGUOUS,
        FlagCode.OUT_OF_RANGE,
        FlagCode.FIELD_MISSING,
    }
)
_CORE_KEYS: Final[frozenset[str]] = frozenset(
    {
        "width_mm", "aspect_ratio", "construction", "rim_in", "load_index", "load_index_dual",
        "speed_symbol", "dot.week", "dot.year",
    }
)  # fmt: skip
_COUNTED_FIELDS: Final[frozenset[str]] = frozenset(
    {
        "width_mm", "aspect_ratio", "rim_in", "load_index", "load_index_dual", "speed_symbol", "size",
        "dot", "dot.week", "dot.year",
    }
)  # fmt: skip
_INHERITED: Final[dict[str, str]] = {
    "load_kg": "load_index",
    "load_kg_dual": "load_index_dual",
    "speed_kmh": "speed_symbol",
}


def _count(flags: Iterable[Flag], code: FlagCode, field: str) -> int:
    return sum(1 for f in flags if f.code is code and f.field == field)


def size_field_confidences(
    present: Iterable[str], flags: Iterable[Flag], *, loose_format: bool, class_evidence: bool
) -> dict[str, float]:
    """Per-field confidence for the size/service fields in ``present`` (keys are TyreSpec paths)."""
    flag_list = list(flags)
    conf: dict[str, float] = {}
    for key in present:
        if key in _INHERITED:
            continue
        value = BASE_CLEAN
        if key == "vehicle_class" and not class_evidence:
            value = DEFAULT_CLASS_CONFIDENCE
        value *= OCR_FACTOR ** _count(flag_list, FlagCode.OCR_CORRECTION, key)
        if _count(flag_list, FlagCode.PARSE_AMBIGUOUS, key):
            value *= AMBIGUOUS_FACTOR
        if loose_format and key in ("width_mm", "aspect_ratio"):
            value *= FORMAT_FACTOR
        conf[key] = round(value, 4)
    for derived, source in _INHERITED.items():
        if derived in present and source in conf:
            conf[derived] = conf[source]
    return conf


def overall_confidence(field_confidence: Mapping[str, float], flags: Iterable[Flag]) -> float:
    """min(core field confidences) x (1 - MISSING_PENALTY x n_missing) x AMBIGUOUS_FACTOR if unattributed doubt."""
    flag_list = list(flags)
    core = [v for k, v in field_confidence.items() if k in _CORE_KEYS]
    missing = {
        f.field
        for f in flag_list
        if f.field in _COUNTED_FIELDS
        and (
            f.code in (FlagCode.FIELD_MISSING, FlagCode.OUT_OF_RANGE)
            or (f.code is FlagCode.PARSE_AMBIGUOUS and f.field == "dot")
        )
    }
    value = min(core) if core else BASE_CLEAN
    value *= max(0.0, 1.0 - MISSING_PENALTY * len(missing))
    unattributed = any(
        f.code is FlagCode.PARSE_AMBIGUOUS and f.field not in field_confidence and f.field != "dot"
        for f in flag_list
    )
    if unattributed:
        value *= AMBIGUOUS_FACTOR
    return round(min(1.0, max(0.0, value)), 2)


def is_ok(confidence: float, flags: Iterable[Flag]) -> bool:
    """ok iff confidence reaches the threshold and no blocking flag is present (TYRE_OLD never blocks)."""
    return confidence >= OK_MIN_CONFIDENCE and not any(f.code in BLOCKING_FLAGS for f in flags)
