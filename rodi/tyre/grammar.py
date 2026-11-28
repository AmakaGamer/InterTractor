"""Raw grammar for tyre-code text: size, service description, markings, DOT -> ``ParsedFields``.

No table lookups (kg, km/h) and no status/confidence policy: that is the assembly step. Only observations are
reported: the values read, OCR corrections (flags with contract field paths), grammar-level ambiguities and the
text spans that were consumed.

Order of work (``parse_fields``): preprocess -> DOT (masked) -> size (strict regex first, OCR-tolerant regex only
if the strict one finds nothing) -> service (same two passes) -> markings -> leftover tokens. The ``ZR`` token is
matched by the strict pass before any OCR repair, so ``225/45ZR17`` is never read as digits.

Safety: input longer than ``MAX_INPUT_CHARS`` is rejected before any regex runs; regexes have bounded quantifiers
and no nested repetition; whitespace is collapsed to single spaces first. Never raises on any string.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from datetime import date
from re import Match, Pattern

from rodi.contracts import Flag, FlagCode, TyreMarking
from rodi.tyre.dot import DotParse, parse_dot
from rodi.tyre.normalize import Corrected, correct_digits, correct_speed_symbol
from rodi.tyre.tables import SPEED_KMH, load_kg

MAX_INPUT_CHARS = 512  # ReDoS / abuse guard (plan 3.1): a tyre code is < 60 chars, even with brand text.

_DASHES = "‐‑‒–—−"  # noqa: RUF001  (hyphen, non-breaking hyphen, figure/en/em dash, minus)
_STRICT_DIGIT = "[0-9]"
_TOLERANT_DIGIT = "[0-9OoIl|iSsBZz]"  # same set as normalize.DIGIT_CONFUSIONS keys (+ 'L' rejected later)
_SYMBOL = r"A[1-8]|[A-Z]"
_TOLERANT_SYMBOL = r"A[1-8]|[A-Z501]"
# After a speed symbol: not another letter/digit or a marking joiner (M+S), except glued XL/RF (plan 3.2).
_SYMBOL_END = r"(?:(?![A-Za-z0-9+&/])|(?=XL|RF))"
_FLAGS = re.IGNORECASE | re.ASCII


def _size_pattern(digit: str) -> Pattern[str]:
    return re.compile(
        r"(?<![A-Za-z0-9.])(?P<prefix>LT\s?|P|T)?"
        rf"(?P<width>{digit}{{3}})"
        rf"(?:(?P<sep>\s*/\s*|\s+)?(?P<aspect>{digit}{{2}}))?"
        r"(?:\s*(?P<constr>ZR|R|D|B|-)\s*|(?(aspect)\s+|(?!)))"
        rf"(?P<rim>{digit}{{2}}(?:\.5)?)"
        r"(?P<comm>\s?C(?![A-Za-z]))?"
        rf"(?!{digit})",
        _FLAGS,
    )


def _service_pattern(digit: str, symbol: str) -> Pattern[str]:
    sym_tail = rf"(?:{symbol})"
    return re.compile(
        r"\s*(?P<body>"
        rf"\((?P<pli>{digit}{{2,3}})?(?P<psym>{sym_tail})\)"
        rf"|(?P<li>{digit}{{2,3}})(?:\s*/\s*(?P<li2>{digit}{{2,3}}))?(?!{digit})"
        rf"(?:\s*(?:\((?P<lsym>{sym_tail})\)|(?P<sym>{sym_tail}){_SYMBOL_END}))?"
        rf"|(?P<sym2>{sym_tail}){_SYMBOL_END}"
        r")",
        _FLAGS,
    )


_STRICT_SIZE = _size_pattern(_STRICT_DIGIT)
_TOLERANT_SIZE = _size_pattern(_TOLERANT_DIGIT)
_STRICT_SERVICE = _service_pattern(_STRICT_DIGIT, _SYMBOL)
_TOLERANT_SERVICE = _service_pattern(_TOLERANT_DIGIT, _TOLERANT_SYMBOL)
_NON_METRIC = re.compile(
    r"\d{1,2}(?:\.\d{1,2})?\s*[x\N{MULTIPLICATION SIGN}]\s*\d{1,2}(?:\.\d{1,2})?\s*(?:R|-)?\s*\d{2}"
    r"|(?<![0-9.])\d{1,2}\.\d{2}\s*-\s*\d{2}(?!\d)",
    _FLAGS,
)
_TOKEN = re.compile(r"[A-Za-z0-9][^\s]*", _FLAGS)

_BOUNDARY_L = r"(?<![A-Za-z0-9])"
_BOUNDARY_R = r"(?![A-Za-z0-9])"
# (regex body, marking); first match masks its text so later patterns cannot reuse it.
_MARKING_RULES: tuple[tuple[str, TyreMarking], ...] = (
    (r"EXTRA\s+LOAD|XL", TyreMarking.XL),
    (r"RF", TyreMarking.RF),
    (r"REINFORCED", TyreMarking.REINFORCED_SIDEWALL),
    (r"RFT|ROF|SSR|ZP|DSST|RUN\s?FLAT|ZERO\s+PRESSURE", TyreMarking.RUN_FLAT),
    (r"M\s?[+&/]\s?S|M\s+S|MS", TyreMarking.M_S),
    (r"3\s?PMSF", TyreMarking.THREE_PMSF),
    (r"TUBELESS|TL", TyreMarking.TUBELESS),
    (r"TT|TUBE\s+TYPE", TyreMarking.TUBE_TYPE),
    (r"RADIAL", TyreMarking.RADIAL),
    (r"FRP|FR", TyreMarking.FR),
    (r"EV", TyreMarking.ELECTRIC),
)
_MARKING_PATTERNS: tuple[tuple[Pattern[str], TyreMarking], ...] = tuple(
    (re.compile(f"{_BOUNDARY_L}(?:{body}){_BOUNDARY_R}", _FLAGS), marking) for body, marking in _MARKING_RULES
)
# Single-token marking words: end of a DOT body (passed to parse_dot).
_DOT_STOP_WORDS: tuple[str, ...] = (
    "XL", "RF", "REINFORCED", "RFT", "ROF", "SSR", "ZP", "DSST", "RUNFLAT", "MS", "3PMSF",
    "TUBELESS", "TL", "TT", "RADIAL", "FR", "FRP", "EV",
)  # fmt: skip

Span = tuple[int, int]


@dataclass(frozen=True)
class ParsedFields:
    """Everything the grammar read, before tables and policy.

    ``text`` is the preprocessed input (empty when ``too_long``). Numeric fields are None when absent in the
    string; out-of-range values are NOT judged here. ``construction`` is "R", "D" or "B" (``ZR`` -> "R" + ``zr``;
    a bare ``-`` -> "D" with a PARSE_AMBIGUOUS flag). ``speed_symbol`` is the uppercase symbol (post OCR repair,
    unvalidated). ``prefix`` is "LT"/"P"/"T"; ``commercial`` is the ``C`` suffix. ``loose_format`` is True when the
    width/aspect separator was a space or missing (step 4 may apply a small format factor).
    ``flags`` hold OCR corrections (field = contract path) plus grammar ambiguities (hyphen, several sizes, class
    conflict, parenthesised non-Y symbol) and FIELD_MISSING for construction/aspect_ratio. Missing load/speed and
    ZR consistency are left to step 4. ``dot`` carries its own flags. ``size_span``/``service_span`` index into
    ``text``; ``unknown_tokens`` are the leftover tokens after masking size, service, DOT and markings.
    """

    text: str
    too_long: bool = False
    non_metric: bool = False
    size_found: bool = False
    prefix: str | None = None
    commercial: bool = False
    width_mm: int | None = None
    aspect_ratio: int | None = None
    construction: str | None = None
    zr: bool = False
    rim_in: float | None = None
    load_index: int | None = None
    load_index_dual: int | None = None
    speed_symbol: str | None = None
    speed_in_parentheses: bool = False
    loose_format: bool = False
    extra_sizes: int = 0
    markings: tuple[TyreMarking, ...] = ()
    dot: DotParse | None = None
    flags: tuple[Flag, ...] = ()
    size_span: Span | None = None
    service_span: Span | None = None
    unknown_tokens: tuple[str, ...] = ()

    @property
    def vehicle_class_code(self) -> str | None:
        """ "LT"/"P"/"T" from the prefix, else "C" for the commercial suffix, else None (caller defaults to P)."""
        return self.prefix or ("C" if self.commercial else None)


@dataclass(frozen=True)
class _Size:
    span: Span
    prefix: str | None
    width: int
    aspect: int | None
    construction_raw: str | None
    rim: float
    commercial: bool
    loose: bool
    flags: tuple[Flag, ...]


@dataclass(frozen=True)
class _Service:
    span: Span
    load: int | None
    load_dual: int | None
    symbol: str | None
    parenthesised: bool
    flags: tuple[Flag, ...]


def preprocess(text: str) -> str:
    """NFKC, dash variants -> "-", control/format chars dropped, whitespace collapsed. Caller checks the length cap."""
    folded = unicodedata.normalize("NFKC", text)
    chars = []
    for char in folded:
        if char in _DASHES:
            chars.append("-")
        elif char.isspace():
            chars.append(" ")
        elif unicodedata.category(char) not in ("Cc", "Cf"):
            chars.append(char)
    return " ".join("".join(chars).split())


def _mask(text: str, spans: list[Span]) -> str:
    """Replace each span by spaces (same length, so offsets stay valid)."""
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _slot(raw: str, field: str) -> Corrected | None:
    """Digits of one slot with OCR repair; None unless at least half the characters are real digits."""
    if sum(c in "0123456789" for c in raw) * 2 < len(raw):
        return None
    return correct_digits(raw, field=field)


def _read_size(match: Match[str]) -> _Size | None:
    width = _slot(match["width"], "width_mm")
    aspect = _slot(match["aspect"], "aspect_ratio") if match["aspect"] else None
    rim_text = match["rim"]
    rim = _slot(rim_text[:2], "rim_in")
    if width is None or rim is None or (match["aspect"] and aspect is None):
        return None
    flags = width.flags + (aspect.flags if aspect else ()) + rim.flags
    sep = match["sep"]
    loose = bool(match["aspect"]) and (sep is None or "/" not in sep)
    construction = match["constr"].upper() if match["constr"] else None
    return _Size(
        span=match.span(),
        prefix=match["prefix"].strip().upper() if match["prefix"] else None,
        width=int(width.value),
        aspect=int(aspect.value) if aspect else None,
        construction_raw=construction,
        rim=int(rim.value) + (0.5 if rim_text.endswith(".5") else 0.0),
        commercial=match["comm"] is not None,
        loose=loose,
        flags=flags,
    )


def _scan_sizes(text: str, pattern: Pattern[str]) -> list[_Size]:
    sizes: list[_Size] = []
    for match in pattern.finditer(text):
        size = _read_size(match)
        if size is not None:
            sizes.append(size)
    return sizes


def _read_symbol(raw: str, *, tolerant: bool) -> Corrected | None:
    if raw.isalpha() or not tolerant:
        return Corrected(raw.upper())
    return correct_speed_symbol(raw, SPEED_KMH.keys())


def _read_service(text: str, start: int, end: int, *, tolerant: bool) -> _Service | None:
    pattern = _TOLERANT_SERVICE if tolerant else _STRICT_SERVICE
    match = pattern.match(text, start, end)
    if match is None:
        return None
    load_raw = match["pli"] or match["li"]
    load = _slot(load_raw, "load_index") if load_raw else None
    dual = _slot(match["li2"], "load_index_dual") if match["li2"] else None
    symbol_raw = match["psym"] or match["lsym"] or match["sym"] or match["sym2"]
    symbol = _read_symbol(symbol_raw, tolerant=tolerant) if symbol_raw else None
    if (load_raw and load is None) or (match["li2"] and dual is None) or (symbol_raw and symbol is None):
        return None
    parenthesised = bool(match["psym"] or match["lsym"])
    flags = tuple(f for part in (load, dual, symbol) if part for f in part.flags)
    if parenthesised and symbol is not None and symbol.value != "Y":
        flags += (
            Flag(
                code=FlagCode.PARSE_AMBIGUOUS,
                message="speed symbol in parentheses is not Y",
                field="speed_symbol",
            ),
        )
    return _Service(
        span=match.span("body"),
        load=int(load.value) if load else None,
        load_dual=int(dual.value) if dual else None,
        symbol=symbol.value if symbol else None,
        parenthesised=parenthesised,
        flags=flags,
    )


_SERVICE_SCAN = re.compile(
    r"(?<![A-Za-z0-9/(.])\d{2,3}(?:/\d{2,3})?\s?\(?[A-Z]\)?(?![A-Za-z0-9])",
    re.IGNORECASE | re.ASCII,
)
_THREE_DIGITS = re.compile(r"\d{3}")


def _split_glued_symbol(text: str, strict: _Service) -> _Service | None:
    """``915`` (load > table) -> load 91 + symbol read from the last digit (5->S), flagged as OCR correction."""
    raw = text[strict.span[0] : strict.span[1]].strip()
    if strict.symbol is not None or strict.load_dual is not None or not _THREE_DIGITS.fullmatch(raw):
        return None
    if load_kg(int(raw)) is not None:
        return None  # a valid 3-digit load index (e.g. 104): never reinterpreted
    load = int(raw[:2])
    symbol = correct_speed_symbol(raw[2], SPEED_KMH.keys())
    if symbol is None or not symbol.flags or load_kg(load) is None:
        return None
    return _Service(strict.span, load, None, symbol.value, False, symbol.flags)


def _scan_service(masked: str) -> tuple[_Service | None, tuple[Flag, ...]]:
    """Exactly one strict service description anywhere in ``masked``; several distinct ones -> ambiguity flag."""
    found: dict[tuple[int | None, int | None, str | None], _Service] = {}
    for match in _SERVICE_SCAN.finditer(masked):
        service = _read_service(masked, match.start(), match.end(), tolerant=False)
        if service is not None and service.symbol is not None:
            found.setdefault((service.load, service.load_dual, service.symbol), service)
    if len(found) == 1:
        return next(iter(found.values())), ()
    if found:
        flag = Flag(
            code=FlagCode.PARSE_AMBIGUOUS,
            message="several load/speed descriptions found",
            field="speed_symbol",
        )
        return None, (flag,)
    return None, ()


def _find_service(text: str, start: int, end: int) -> _Service | None:
    """Strict pass first; the tolerant pass wins only if the strict one has no symbol and the repair adds one."""
    strict = _read_service(text, start, end, tolerant=False)
    if strict is not None and (glued := _split_glued_symbol(text, strict)) is not None:
        return glued
    if strict is not None and strict.symbol is not None:
        return strict
    tolerant = _read_service(text, start, end, tolerant=True)
    if tolerant is not None and tolerant.flags and tolerant.symbol is not None:
        return tolerant
    if tolerant is not None and strict is None and tolerant.flags:
        return tolerant
    return strict


def _find_markings(text: str) -> tuple[tuple[TyreMarking, ...], str]:
    """Return markings (deduped, TyreMarking declaration order) and the text with matched tokens masked."""
    found: set[TyreMarking] = set()
    for pattern, marking in _MARKING_PATTERNS:
        spans = [m.span() for m in pattern.finditer(text)]
        if spans:
            found.add(marking)
            text = _mask(text, spans)
    return tuple(m for m in TyreMarking if m in found), text


def _leftover_tokens(text: str) -> tuple[str, ...]:
    words = (match.group().strip(":,;.-") for match in _TOKEN.finditer(text))
    return tuple(word for word in words if word)


def _size_flags(size: _Size, extra: int) -> tuple[Flag, ...]:
    flags = list(size.flags)
    if size.construction_raw == "-":
        flags.append(
            Flag(
                code=FlagCode.PARSE_AMBIGUOUS,
                message="'-' read as diagonal construction",
                field="construction",
            )
        )
    if size.construction_raw is None:
        flags.append(
            Flag(code=FlagCode.FIELD_MISSING, message="no construction letter", field="construction")
        )
    if size.aspect is None:
        flags.append(Flag(code=FlagCode.FIELD_MISSING, message="no aspect ratio", field="aspect_ratio"))
    if size.prefix is not None and size.commercial:
        flags.append(
            Flag(
                code=FlagCode.PARSE_AMBIGUOUS,
                message=f"prefix {size.prefix} conflicts with C suffix",
                field="vehicle_class",
            )
        )
    if extra:
        flags.append(Flag(code=FlagCode.PARSE_AMBIGUOUS, message="several size codes found", field="size"))
    return tuple(flags)


def _construction(raw: str | None) -> tuple[str | None, bool]:
    """(construction letter, zr) from the raw token."""
    if raw == "ZR":
        return "R", True
    if raw == "-":
        return "D", False
    return raw, False


def _build_size_fields(masked: str) -> tuple[dict[str, object], tuple[Flag, ...], list[Span]]:
    """Size + service fields (as ParsedFields kwargs), their flags and the consumed spans."""
    sizes = _scan_sizes(masked, _STRICT_SIZE) or _scan_sizes(masked, _TOLERANT_SIZE)
    if not sizes:
        return {"non_metric": _NON_METRIC.search(masked) is not None}, (), []
    size = sizes[0]
    construction, zr = _construction(size.construction_raw)
    flags = _size_flags(size, len(sizes) - 1)
    limit = sizes[1].span[0] if len(sizes) > 1 else len(masked)
    service = _find_service(masked, size.span[1], limit)
    if service is None and len(sizes) == 1:
        scan_text = _mask(masked, [s.span for s in sizes])
        service, scan_flags = _scan_service(scan_text)
        flags += scan_flags
    spans = [size.span]
    fields: dict[str, object] = {
        "size_found": True,
        "prefix": size.prefix,
        "commercial": size.commercial,
        "width_mm": size.width,
        "aspect_ratio": size.aspect,
        "construction": construction,
        "zr": zr,
        "rim_in": size.rim,
        "loose_format": size.loose,
        "extra_sizes": len(sizes) - 1,
        "size_span": size.span,
    }
    if service is not None:
        spans.append(service.span)
        flags += service.flags
        fields |= {
            "load_index": service.load,
            "load_index_dual": service.load_dual,
            "speed_symbol": service.symbol,
            "speed_in_parentheses": service.parenthesised,
            "service_span": service.span,
        }
    return fields, flags, spans


def _extra_dot_flags(dot: DotParse | None, masked: str, reference_date: date) -> tuple[tuple[Flag, ...], str]:
    """A second DOT with a different date contradicts the first: ambiguity flag. The second DOT is masked too."""
    if dot is None:
        return (), masked
    second = parse_dot(masked, reference_date=reference_date, stop_words=_DOT_STOP_WORDS)
    if second is None:
        return (), masked
    masked = _mask(masked, [second.span])
    first_date = (dot.dot.week, dot.dot.year)
    if second.has_date and (second.dot.week, second.dot.year) != first_date:
        flag = Flag(code=FlagCode.PARSE_AMBIGUOUS, message="several different DOT dates", field="dot")
        return (flag,), masked
    return (), masked


_STRAY_SYMBOL = re.compile(r"(?<![A-Za-z0-9])\([A-Z]\)(?![A-Za-z0-9])", _FLAGS)
_STRAY_ZR = re.compile(r"(?<![A-Za-z0-9])ZR(?![A-Za-z0-9])", _FLAGS)


def _leftover_conflicts(remaining: str, fields: dict[str, object]) -> tuple[Flag, ...]:
    """Speed symbol in parentheses or ``ZR`` left over after the size/service were read: the string contradicts itself."""
    if not fields.get("size_found"):
        return ()
    flags: list[Flag] = []
    if _STRAY_SYMBOL.search(remaining):
        flags.append(
            Flag(
                code=FlagCode.PARSE_AMBIGUOUS,
                message="stray parenthesised speed symbol",
                field="speed_symbol",
            )
        )
    if _STRAY_ZR.search(remaining):
        flags.append(Flag(code=FlagCode.PARSE_AMBIGUOUS, message="stray ZR marking", field="construction"))
    return tuple(flags)


def parse_fields(text: str, *, reference_date: date) -> ParsedFields:
    """Parse a transcribed tyre code into raw fields. Never raises; unusable input yields an empty result.

    ``reference_date`` is only forwarded to the DOT parser. Check ``too_long``/``non_metric``/``size_found``/
    ``dot`` to decide the status; the grammar does not.
    """
    if len(text) > MAX_INPUT_CHARS:
        return ParsedFields(text="", too_long=True)
    clean = preprocess(text)
    dot = parse_dot(clean, reference_date=reference_date, stop_words=_DOT_STOP_WORDS) if clean else None
    masked = _mask(clean, [dot.span] if dot else [])
    dot_flags, masked = _extra_dot_flags(dot, masked, reference_date)
    fields, flags, size_spans = _build_size_fields(masked)
    markings, remaining = _find_markings(_mask(masked, size_spans))
    return ParsedFields(
        text=clean,
        markings=markings,
        dot=dot,
        flags=flags + dot_flags + _leftover_conflicts(remaining, fields),
        unknown_tokens=_leftover_tokens(remaining),
        **fields,  # type: ignore[arg-type]
    )
