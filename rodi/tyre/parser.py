"""Assembly of the L1 tyre-code parser: grammar fields -> validated ``TyreSpec`` + status/confidence.

``decode_tyre_text`` is pure and never raises on any string; ``parse_tyre_code`` wraps it in the contract
envelope (``TyreCodeResult``) and additionally turns an unexpected internal failure into ``status=error``.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import date
from typing import Final

from rodi.contracts import (
    Construction,
    Flag,
    FlagCode,
    Meta,
    Origin,
    Status,
    TyreCodeResult,
    TyreSpec,
    VehicleClass,
)
from rodi.tyre import policy
from rodi.tyre.grammar import MAX_INPUT_CHARS, ParsedFields, parse_fields
from rodi.tyre.tables import (
    LOAD_INDEX_MAX,
    LOAD_INDEX_MIN,
    SPEED_RANK,
    Y_PAREN_MIN_KMH,
    ZR_MIN_KMH,
    load_kg,
    speed_kmh,
)

logger = logging.getLogger(__name__)

METHOD: Final[str] = "l1_parser"
PARSER_VERSION: Final[str] = "1"
_CLASS_BY_PREFIX: Final[dict[str, VehicleClass]] = {
    "LT": VehicleClass.LIGHT_TRUCK,
    "P": VehicleClass.PASSENGER,
    "T": VehicleClass.TEMPORARY,
    "C": VehicleClass.COMMERCIAL,
}
_RENDERED_PREFIX: Final[dict[VehicleClass, str]] = {
    VehicleClass.LIGHT_TRUCK: "LT",
    VehicleClass.TEMPORARY: "T",
}
_ZR_MIN_SYMBOL: Final[str] = "V"  # ZR means "above 240 km/h": a rating below V is inconsistent.


@dataclass(frozen=True)
class TyreDecoding:
    """Pure result of decoding one string (``spec`` is None when nothing usable was read)."""

    spec: TyreSpec | None
    status: Status
    confidence: float
    flags: tuple[Flag, ...]
    field_confidence: dict[str, float]
    reason: str | None
    reference_date: date


def _flag(code: FlagCode, message: str, field: str) -> Flag:
    return Flag(code=code, message=message, field=field)


def _in_range(
    value: float | None, bounds: tuple[float, float], field: str, flags: list[Flag]
) -> float | None:
    """Value if inside the contract bounds, else None + OUT_OF_RANGE (never clamped)."""
    if value is None:
        return None
    if bounds[0] <= value <= bounds[1]:
        return value
    flags.append(
        _flag(FlagCode.OUT_OF_RANGE, f"{field} {value:g} outside {bounds[0]:g}-{bounds[1]:g}", field)
    )
    return None


def _size_values(parsed: ParsedFields, flags: list[Flag]) -> dict[str, object]:
    width = _in_range(parsed.width_mm, policy.WIDTH_RANGE_MM, "width_mm", flags)
    aspect = _in_range(parsed.aspect_ratio, policy.ASPECT_RANGE, "aspect_ratio", flags)
    rim = _in_range(parsed.rim_in, policy.RIM_RANGE_IN, "rim_in", flags)
    for name, value in (("width_mm", width), ("aspect_ratio", aspect)):
        if value is not None and int(value) % policy.SIZE_STEP:
            flags.append(_flag(FlagCode.PARSE_AMBIGUOUS, f"{name} {int(value)} is not a multiple of 5", name))
    return {
        "width_mm": None if width is None else int(width),
        "aspect_ratio": None if aspect is None else int(aspect),
        "rim_in": rim,
        "construction": Construction(parsed.construction) if parsed.construction else None,
        "zr": parsed.zr,
    }


def _load(index: int | None, field: str, flags: list[Flag]) -> tuple[int | None, int | None]:
    """(load index kept, kg). Index outside the 60-130 table -> kg None + OUT_OF_RANGE; > 279 is dropped too."""
    if index is None:
        return None, None
    kg = load_kg(index)
    if kg is None:
        message = f"load index {index} outside {LOAD_INDEX_MIN}-{LOAD_INDEX_MAX} table"
        flags.append(_flag(FlagCode.OUT_OF_RANGE, message, field))
        kept = index if index <= policy.LOAD_INDEX_CONTRACT_MAX else None
        return kept, None
    return index, kg


def _speed_values(parsed: ParsedFields, flags: list[Flag]) -> dict[str, object]:
    symbol = parsed.speed_symbol.upper() if parsed.speed_symbol else None
    kmh = speed_kmh(symbol) if symbol else None
    if symbol is not None and kmh is None:
        flags.append(_flag(FlagCode.OUT_OF_RANGE, f"unknown speed symbol {symbol}", "speed_symbol"))
        symbol = None
    minimum = False
    if symbol is None and parsed.zr:
        kmh, minimum = ZR_MIN_KMH, True
    elif symbol == "Y" and parsed.speed_in_parentheses:
        kmh, minimum = Y_PAREN_MIN_KMH, True
    if symbol is None:
        flags.append(_flag(FlagCode.FIELD_MISSING, "no speed symbol", "speed_symbol"))
    elif parsed.zr and SPEED_RANK[symbol] < SPEED_RANK[_ZR_MIN_SYMBOL]:
        flags.append(
            _flag(FlagCode.PARSE_AMBIGUOUS, f"ZR with speed symbol {symbol} below V", "speed_symbol")
        )
    return {"speed_symbol": symbol, "speed_kmh": kmh, "speed_is_minimum": minimum}


def _service_values(parsed: ParsedFields, flags: list[Flag]) -> dict[str, object]:
    index, kg = _load(parsed.load_index, "load_index", flags)
    dual, kg_dual = _load(parsed.load_index_dual, "load_index_dual", flags)
    if parsed.load_index is None:
        flags.append(_flag(FlagCode.FIELD_MISSING, "no load index", "load_index"))
    if (
        parsed.load_index is not None
        and parsed.load_index_dual is not None
        and parsed.load_index < parsed.load_index_dual
    ):
        flags.append(_flag(FlagCode.PARSE_AMBIGUOUS, "dual load index above the first", "load_index_dual"))
    values: dict[str, object] = {
        "load_index": index,
        "load_index_dual": dual,
        "load_kg": kg,
        "load_kg_dual": kg_dual,
    }
    return values | _speed_values(parsed, flags)


def _vehicle_class(parsed: ParsedFields) -> VehicleClass:
    code = parsed.vehicle_class_code
    return _CLASS_BY_PREFIX[code] if code else VehicleClass.PASSENGER


def _fmt_rim(rim_in: float) -> str:
    return f"{rim_in:.1f}".rstrip("0").rstrip(".") if rim_in != int(rim_in) else str(int(rim_in))


def _service_text(spec: TyreSpec) -> str:
    load = "" if spec.load_index is None else str(spec.load_index)
    if load and spec.load_index_dual is not None:
        load += f"/{spec.load_index_dual}"
    symbol = spec.speed_symbol or ""
    if symbol == "Y" and spec.speed_is_minimum:
        symbol = "(Y)"
    return load + symbol


def render_normalized(spec: TyreSpec, *, prefix: str | None = None) -> str | None:
    """The single canonical renderer (None without width or rim): ``[prefix]W/A [Z]Rrim[C] load[/dual]symbol``.

    Prefix rule: an explicit ``prefix`` (what the text said, e.g. "P") wins; otherwise LT and T are derived from
    ``vehicle_class`` and passenger/commercial render none (a spec cannot tell an explicit "P" from the default).
    """
    if prefix is None:
        prefix = _RENDERED_PREFIX.get(spec.vehicle_class, "") if spec.vehicle_class else ""
    if spec.width_mm is None or spec.rim_in is None:
        return None
    size = f"{prefix}{spec.width_mm}"
    if spec.aspect_ratio is not None:
        size += f"/{spec.aspect_ratio}"
    construction = (
        "ZR"
        if spec.zr and spec.construction is Construction.RADIAL
        else (spec.construction.value if spec.construction else "")
    )
    size += f" {construction}{_fmt_rim(spec.rim_in)}"
    if spec.vehicle_class is VehicleClass.COMMERCIAL:
        size += "C"
    service = _service_text(spec)
    return f"{size} {service}" if service else size


def _failure(reason: str, flags: tuple[Flag, ...], ref: date) -> TyreDecoding:
    return TyreDecoding(None, Status.UNMEASURABLE, 0.0, flags, {}, reason, ref)


def _finish(spec: TyreSpec, flags: list[Flag], conf: dict[str, float], ref: date) -> TyreDecoding:
    unique = tuple({(f.code, f.message, f.field): f for f in flags}.values())
    confidence = policy.overall_confidence(conf, unique)
    ok = policy.is_ok(confidence, unique)
    status = Status.OK if ok else Status.LOW_CONFIDENCE
    reason = (
        None
        if ok
        else "needs verification: "
        + ", ".join(
            sorted({f.code.value for f in unique if f.code in policy.BLOCKING_FLAGS}) or ["low confidence"]
        )
    )
    return TyreDecoding(spec, status, confidence, unique, conf, reason, ref)


def _decode_dot_only(text: str, parsed: ParsedFields, ref: date) -> TyreDecoding:
    """DOT without a size (plan resolution D3): low_confidence, partial spec with only ``dot``."""
    assert parsed.dot is not None  # noqa: S101  (caller checked)
    message = "non-metric size not supported" if parsed.non_metric else "no tyre size found"
    flags = [_flag(FlagCode.FIELD_MISSING, message, "size"), *parsed.dot.flags]
    spec = TyreSpec(raw=text, dot=parsed.dot.dot)
    return _finish(spec, flags, dict(parsed.dot.field_confidence), ref)


def _decode_size(text: str, parsed: ParsedFields, ref: date) -> TyreDecoding:
    flags = list(parsed.flags)
    values = _size_values(parsed, flags) | _service_values(parsed, flags)
    if values["width_mm"] is None and values["rim_in"] is None:
        return _failure("tyre size not readable (width and rim missing or out of range)", tuple(flags), ref)
    dot = parsed.dot
    if dot is not None:
        flags.extend(dot.flags)
    values["vehicle_class"] = _vehicle_class(parsed)
    values["markings"] = list(parsed.markings)
    spec = TyreSpec(raw=text, dot=dot.dot if dot else None, **values)
    present = [
        k for k, v in values.items() if v is not None and k not in ("markings", "zr", "speed_is_minimum")
    ]
    conf = policy.size_field_confidences(
        present, flags, loose_format=parsed.loose_format, class_evidence=parsed.vehicle_class_code is not None
    )
    if dot is not None:
        conf.update(dot.field_confidence)
    normalized = render_normalized(spec, prefix=parsed.prefix or "")
    return _finish(spec.model_copy(update={"normalized": normalized}), flags, conf, ref)


def sanitize_text(text: str) -> str:
    """Replace characters that cannot be encoded as UTF-8 (lone surrogates) by "?"; idempotent."""
    return text.encode("utf-8", "replace").decode("utf-8")


def decode_tyre_text(text: str, *, reference_date: date | None = None) -> TyreDecoding:
    """Decode one transcribed tyre code. Pure; unusable input gives ``status=unmeasurable`` with a reason."""
    text = sanitize_text(text)
    ref = reference_date or date.today()
    parsed = parse_fields(text, reference_date=ref)
    if parsed.too_long:
        return _failure(f"input too long (> {MAX_INPUT_CHARS} characters)", (), ref)
    if not parsed.text:
        return _failure("empty input", (), ref)
    if parsed.size_found:
        return _decode_size(text, parsed, ref)
    if parsed.dot is not None and parsed.dot.has_date:
        return _decode_dot_only(text, parsed, ref)
    if parsed.non_metric:
        return _failure("non-metric size not supported", (), ref)
    flags = tuple(parsed.dot.flags) if parsed.dot else ()
    return _failure("no tyre size found", flags, ref)


def _to_result(decoding: TyreDecoding, text: str, element_id: str) -> TyreCodeResult:
    needs = decoding.status is not Status.OK
    return TyreCodeResult(
        level=1,
        element_id=element_id,
        status=decoding.status,
        confidence=decoding.confidence,
        needs_verification=needs,
        flags=list(decoding.flags),
        reason=decoding.reason,
        origin=Origin.AUTO,
        meta=Meta(
            method=METHOD,
            extra={"reference_date": decoding.reference_date.isoformat(), "parser_version": PARSER_VERSION},
        ),
        spec=decoding.spec,
        transcription=text,
        field_confidence=decoding.field_confidence,
    )


def parse_tyre_code(text: str, *, element_id: str, reference_date: date | None = None) -> TyreCodeResult:
    """Registry entry point (``TyreCodeParser``). Never raises: internal failure -> ``status=error`` + reason."""
    text = sanitize_text(text)
    try:
        return _to_result(decode_tyre_text(text, reference_date=reference_date), text, element_id)
    except Exception:
        logger.exception("tyre code parser failed unexpectedly")
        return TyreCodeResult(
            level=1,
            element_id=element_id,
            status=Status.ERROR,
            confidence=0.0,
            needs_verification=True,
            reason="internal parser error",
            meta=Meta(method=METHOD),
            transcription=text,
        )
