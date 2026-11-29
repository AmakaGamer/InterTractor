"""DOT / TIN parsing: ``DOT 4B2X 3423`` -> plant ``4B``, size ``2X``, week 34, year 2023.

Pure functions: the caller passes ``reference_date``. Never raises. The ``DOT`` keyword is required (a bare ``3423``
is not a DOT). Ambiguous or out-of-range dates become ``None`` plus a flag, never a clamped value.
"""

from __future__ import annotations

import re
from collections.abc import Collection, Mapping
from dataclasses import dataclass, field
from datetime import date, timedelta
from types import MappingProxyType

from rodi.contracts import DotCode, Flag, FlagCode
from rodi.tyre.normalize import Corrected, correct_digits

MAX_DOT_BODY_CHARS = 16  # TIN is at most ~13 alphanumerics; a little slack for OCR noise.
TYRE_OLD_YEARS = 6.0  # common manufacturer advice (replace at ~6-10 years), not a legal rule; tune.
DOT_FUTURE_TOLERANCE_DAYS = 30  # production date may be slightly after "today" (stock dated ahead); tune.
DAYS_PER_YEAR = 365.25
MIN_REAL_DIGITS_TOLERANT = 3  # of 4 date chars, at least this many must be real digits to accept OCR repair.
BASE_CONFIDENCE = 0.98  # strict, clean read (guess; same value as the parser's BASE_CLEAN).
THREE_DIGIT_WEEK_CONFIDENCE = 0.5  # week of a pre-2000 code is readable but the decade is unknown.
FREE_TEXT_CONFIDENCE = 0.8  # plant/size/options are free text we cannot validate (guess).

# "DOT", "D.O.T.", "D0T", "DOT:"; not preceded by a letter. Glued bodies (DOT4B2X3423) are allowed.
_KEYWORD_RE = re.compile(r"(?<![A-Za-z])D\.?[O0]\.?T\b\.?:?|(?<![A-Za-z])D\.?[O0]\.?T(?=\d)", re.IGNORECASE)
_TOKEN_RE = re.compile(r"[\s:,\-]*([A-Za-z0-9][A-Za-z0-9.]*)")
_DIGIT_LIKE = frozenset("0123456789OoIli|SsBZz")
# A token that starts a tyre size (205/55..., 205 R16, 205ZR17, 20555R16, P205/...): it can never belong to a DOT.
_SIZE_START_RE = re.compile(r"(?:LT|P|T)?\d{3}(?:\s*/|\s*Z?R\s*\d{2})|\d{5}\s*Z?R\s*\d{2}", re.IGNORECASE)


@dataclass(frozen=True)
class DotParse:
    """Outcome of ``parse_dot``.

    ``dot`` is the contract value; ``flags`` are everything noticed while parsing; ``field_confidence`` keys are
    contract paths (``dot.week``, ``dot.year``, ``dot.plant_code`` ...), absent when the field is None.
    ``span`` is the (start, end) slice of the input text used by the DOT, so callers can mask it.
    """

    dot: DotCode
    span: tuple[int, int]
    flags: tuple[Flag, ...] = ()
    field_confidence: Mapping[str, float] = field(default_factory=lambda: MappingProxyType({}))

    @property
    def has_date(self) -> bool:
        return self.dot.week is not None or self.dot.year is not None


def production_date(week: int, year: int) -> date:
    """Monday-less approximation used for age: Jan 1 + (week-1)*7 days, clamped to Dec 31."""
    candidate = date(year, 1, 1) + timedelta(days=(week - 1) * 7)
    return min(candidate, date(year, 12, 31))


def age_years(week: int, year: int, reference_date: date) -> float | None:
    """Age in years at ``reference_date`` (2 decimals); None if the date is beyond the future tolerance."""
    produced = production_date(week, year)
    days = (reference_date - produced).days
    if days < -DOT_FUTURE_TOLERANCE_DAYS:
        return None
    return round(max(days, 0) / DAYS_PER_YEAR, 2)


def _is_strict_digits(text: str) -> bool:
    return bool(text) and all(c in "0123456789" for c in text)


def _looks_like_date_token(token: str) -> bool:
    """True when ``token`` ends the DOT body (a 4-digit date, possibly OCR-damaged, or a glued code ending in one)."""
    if len(token) >= 4 and _is_strict_digits(token[-4:]):
        return True
    return len(token) == 4 and _tolerant_date_ok(token)


def _tolerant_date_ok(chars: str) -> bool:
    if len(chars) != 4 or not all(c in _DIGIT_LIKE for c in chars):
        return False
    return sum(c in "0123456789" for c in chars) >= MIN_REAL_DIGITS_TOLERANT


def _ends_body(text: str, pos: int, stops: set[str]) -> bool:
    """True when nothing but end of text, a stop word or a size follows ``pos`` (so a 3-digit token is a date)."""
    match = _TOKEN_RE.match(text, pos)
    if match is None:
        return True
    token = match.group(1).replace(".", "").upper()
    return token in stops or _SIZE_START_RE.match(text, match.start(1)) is not None


def _collect_body(text: str, start: int, stop_words: Collection[str]) -> tuple[list[str], int]:
    """Gather alphanumeric tokens after the keyword. Returns (tokens without dots, end index in ``text``).

    The body stops at a stop word, at a token that starts a size, after a 4-digit date token, or after a 3-digit
    token that is followed by the end / a stop word / a size. A 3-digit token followed by anything else is left out.
    """
    tokens: list[str] = []
    total = 0
    pos = start
    stops = {w.upper() for w in stop_words}
    while True:
        match = _TOKEN_RE.match(text, pos)
        if match is None or _SIZE_START_RE.match(text, match.start(1)):
            break
        token = match.group(1).replace(".", "")
        if not token or token.upper() in stops or total + len(token) > MAX_DOT_BODY_CHARS:
            break
        three_digit = len(tokens) > 0 and len(token) == 3 and _is_strict_digits(token)
        if three_digit and not _ends_body(text, match.end(), stops):
            break
        tokens.append(token)
        total += len(token)
        pos = match.end()
        if three_digit or (_looks_like_date_token(token) and not _date_follows_bad_week(token, text, pos)):
            break
    return tokens, pos


def _date_follows_bad_week(token: str, text: str, pos: int) -> bool:
    """True when ``token`` is 4 digits with an impossible week and the next token is another 4-digit group.

    Some TINs carry an extra 4-character code before the date (``DOT 110UT 5504 0725``): the date is the last group.
    """
    if len(token) != 4 or not _is_strict_digits(token) or 1 <= int(token[:2]) <= 53:
        return False
    match = _TOKEN_RE.match(text, pos)
    return match is not None and len(match.group(1)) == 4 and _is_strict_digits(match.group(1))


def _unusable(raw: str, span: tuple[int, int], reference_date: date, why: str) -> DotParse:
    flag = Flag(code=FlagCode.PARSE_AMBIGUOUS, message=why, field="dot")
    return DotParse(DotCode(raw=raw, reference_date=reference_date), span, (flag,))


def _split_tail(body: str, tokens: list[str]) -> tuple[str, str, bool] | None:
    """Return (prefix, tail, is_four_digit) or None. Order matters: see comments."""
    last = tokens[-1]
    if len(tokens) > 1 and len(last) == 3 and _is_strict_digits(last):
        return body[:-3], body[-3:], False
    if len(body) >= 4 and _is_strict_digits(body[-4:]):
        return body[:-4], body[-4:], True
    if len(body) >= 4 and _is_strict_digits(body[-3:]) and body[-4].isalpha():
        return body[:-3], body[-3:], False
    if _tolerant_date_ok(body[-4:]):
        return body[:-4], body[-4:], True
    if len(body) == 3 and _is_strict_digits(body):
        return "", body, False
    return None


def _free_text_fields(prefix: str) -> tuple[str | None, str | None, str | None]:
    plant, size, options = prefix[0:2], prefix[2:4], prefix[4:]
    return plant or None, size or None, options or None


def _confidence_for_free_text(plant: str | None, size: str | None, options: str | None) -> dict[str, float]:
    values = (("plant_code", plant), ("size_code", size), ("options_code", options))
    return {f"dot.{name}": FREE_TEXT_CONFIDENCE for name, value in values if value is not None}


def _parse_three_digit(
    raw: str, span: tuple[int, int], prefix: str, tail: str, reference_date: date
) -> DotParse:
    """Pre-2000 ``WWY`` tail: the week is kept, the year stays None (decade unknown)."""
    plant, size, options = _free_text_fields(prefix)
    confidence = _confidence_for_free_text(plant, size, options)
    flags = [
        Flag(code=FlagCode.DOT_AMBIGUOUS, message="pre-2000 3-digit code, decade unknown", field="dot.year")
    ]
    week = _valid_week(correct_digits(tail[:2], field="dot.week"), flags)
    if week is not None:
        confidence["dot.week"] = THREE_DIGIT_WEEK_CONFIDENCE
    dot = DotCode(
        raw=raw,
        plant_code=plant,
        size_code=size,
        options_code=options,
        week=week,
        reference_date=reference_date,
    )
    return DotParse(dot, span, tuple(flags), MappingProxyType(confidence))


def _age_flags(week: int | None, year: int, reference_date: date, flags: list[Flag]) -> float | None:
    """Age in years (None if unknown); appends future-date and old-tyre flags."""
    if year > reference_date.year:
        flags.append(
            Flag(code=FlagCode.OUT_OF_RANGE, message="production year is in the future", field="dot.year")
        )
        return None
    if week is None:
        return None
    age = age_years(week, year, reference_date)
    if age is None:
        flags.append(
            Flag(code=FlagCode.OUT_OF_RANGE, message="production date is in the future", field="dot.year")
        )
    elif age >= TYRE_OLD_YEARS:
        flags.append(
            Flag(
                code=FlagCode.TYRE_OLD,
                message=f"age {age:.1f} years (advice, not a legal rule)",
                field="dot.year",
            )
        )
    return age


def _parse_four_digit(
    raw: str, span: tuple[int, int], prefix: str, tail: str, reference_date: date
) -> DotParse:
    """Normal ``WWYY`` tail (year 20YY)."""
    week_fix = correct_digits(tail[:2], field="dot.week")
    year_fix = correct_digits(tail[2:], field="dot.year")
    if week_fix is None or year_fix is None:  # unreachable after _split_tail; kept as a typed guard
        return _unusable(raw, span, reference_date, "date digits not readable")
    plant, size, options = _free_text_fields(prefix)
    confidence = _confidence_for_free_text(plant, size, options)
    flags: list[Flag] = []
    week = _valid_week(week_fix, flags)
    year = 2000 + int(year_fix.value)
    flags.extend(year_fix.flags)
    if week is not None:
        confidence["dot.week"] = BASE_CONFIDENCE * week_fix.confidence_factor
    confidence["dot.year"] = BASE_CONFIDENCE * year_fix.confidence_factor
    age = _age_flags(week, year, reference_date, flags)
    dot = DotCode(
        raw=raw,
        plant_code=plant,
        size_code=size,
        options_code=options,
        week=week,
        year=year,
        reference_date=reference_date,
        age_years=age,
    )
    return DotParse(dot, span, tuple(flags), MappingProxyType(confidence))


def parse_dot(
    text: str,
    *,
    reference_date: date,
    stop_words: Collection[str] = (),
) -> DotParse | None:
    """Parse the DOT/TIN in ``text``; None when there is no ``DOT`` keyword.

    ``stop_words`` are tokens (e.g. markings such as ``XL``) that end the DOT body. Result status is the caller's
    business: ``has_date`` False means the date could not be used (flags say why).
    """
    keyword = _KEYWORD_RE.search(text)
    if keyword is None:
        return None
    tokens, end = _collect_body(text, keyword.end(), stop_words)
    raw = text[keyword.start() : end].strip()
    span = (keyword.start(), end)
    body = "".join(tokens)
    split = _split_tail(body, tokens) if tokens else None
    if split is None:
        return _unusable(raw, span, reference_date, "fewer than 3 usable date digits after DOT")
    prefix, tail, four_digit = split
    build = _parse_four_digit if four_digit else _parse_three_digit
    return build(raw, span, prefix, tail, reference_date)


def _valid_week(week_fix: Corrected | None, flags: list[Flag]) -> int | None:
    """Week 1-53 from a corrected value; otherwise None + OUT_OF_RANGE. Appends the correction flags it keeps."""
    if week_fix is None:
        flags.append(
            Flag(code=FlagCode.PARSE_AMBIGUOUS, message="week digits not readable", field="dot.week")
        )
        return None
    week = int(week_fix.value)
    if not 1 <= week <= 53:
        flags.append(
            Flag(code=FlagCode.OUT_OF_RANGE, message=f"week {week:02d} outside 1-53", field="dot.week")
        )
        return None
    flags.extend(week_fix.flags)
    return week
