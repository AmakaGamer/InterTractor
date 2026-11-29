"""Tests for rodi.tyre.dot (DOT/TIN parsing)."""

from __future__ import annotations

from datetime import date

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rodi.contracts import FlagCode
from rodi.tyre.dot import TYRE_OLD_YEARS, DotParse, age_years, parse_dot, production_date

REF = date(2026, 6, 1)


def _parse(text: str, **kwargs: object) -> DotParse:
    result = parse_dot(text, reference_date=REF, **kwargs)  # type: ignore[arg-type]
    assert result is not None
    return result


def _codes(result: DotParse) -> list[FlagCode]:
    return [f.code for f in result.flags]


def test_four_digit_spaced() -> None:
    r = _parse("205/55R16 91V DOT 4B2X 3423")
    d = r.dot
    assert (d.week, d.year) == (34, 2023)
    assert (d.plant_code, d.size_code, d.options_code) == ("4B", "2X", None)
    assert d.reference_date == REF
    assert d.age_years == pytest.approx(2.78, abs=0.02)
    assert r.flags == ()
    assert r.field_confidence["dot.week"] == pytest.approx(0.98)
    assert d.raw == "DOT 4B2X 3423"
    assert r.has_date


def test_glued() -> None:
    d = _parse("DOT4B2X3423").dot
    assert (d.week, d.year, d.plant_code, d.size_code) == (34, 2023, "4B", "2X")


def test_options_code_and_dots() -> None:
    d = _parse("D.O.T. XXXX XXXX 3423").dot
    assert (d.plant_code, d.size_code, d.options_code) == ("XX", "XX", "XXXX")
    assert (d.week, d.year) == (34, 2023)


def test_keyword_variants() -> None:
    for text in ("dot 4B2X 3423", "D0T 4B2X 3423", "DOT: 4B2X 3423"):
        assert _parse(text).dot.week == 34


def test_missing_keyword_is_none() -> None:
    assert parse_dot("4B2X 3423", reference_date=REF) is None
    assert parse_dot("3423", reference_date=REF) is None
    assert parse_dot("", reference_date=REF) is None


def test_three_digit_pre_2000() -> None:
    r = _parse("DOT 4B2X 345")
    assert (r.dot.week, r.dot.year, r.dot.age_years) == (34, None, None)
    assert FlagCode.DOT_AMBIGUOUS in _codes(r)
    assert r.field_confidence["dot.week"] == 0.5
    assert "dot.year" not in r.field_confidence
    assert (r.dot.plant_code, r.dot.size_code) == ("4B", "2X")


def test_three_digit_glued() -> None:
    r = _parse("DOT4B2X345")
    assert (r.dot.week, r.dot.year) == (34, None)
    assert FlagCode.DOT_AMBIGUOUS in _codes(r)


def test_three_digit_with_s_in_prefix_not_misread_as_four_digits() -> None:
    r = _parse("DOT 4B2S345")
    assert (r.dot.week, r.dot.year) == (34, None)
    assert FlagCode.OCR_CORRECTION not in _codes(r)


@pytest.mark.parametrize("text", ["DOT 4B2X 0023", "DOT 4B2X 5423", "DOT 4B2X 9923"])
def test_invalid_week(text: str) -> None:
    r = _parse(text)
    assert r.dot.week is None
    assert r.dot.age_years is None
    assert r.dot.year == 2023
    out = [f for f in r.flags if f.code is FlagCode.OUT_OF_RANGE]
    assert out and out[0].field == "dot.week"


def test_week_53_valid() -> None:
    d = _parse("DOT 4B2X 5323").dot
    assert (d.week, d.year) == (53, 2023)
    assert d.age_years is not None and d.age_years > 2.4


def test_future_year() -> None:
    r = _parse("DOT 4B2X 1030")
    assert r.dot.year == 2030 and r.dot.age_years is None
    assert any(f.code is FlagCode.OUT_OF_RANGE and f.field == "dot.year" for f in r.flags)


def test_future_week_in_current_year_beyond_tolerance() -> None:
    r = _parse("DOT 4B2X 4026")
    assert r.dot.age_years is None
    assert FlagCode.OUT_OF_RANGE in _codes(r)


def test_slightly_future_within_tolerance_age_zero() -> None:
    d = _parse("DOT 4B2X 2326").dot  # week 23 of 2026 starts 2026-06-04, 3 days after REF
    assert d.age_years == 0.0


def test_ocr_o_to_zero_in_date() -> None:
    r = _parse("DOT 4B2X 342O")
    assert (r.dot.week, r.dot.year) == (34, 2020)
    corr = [f for f in r.flags if f.code is FlagCode.OCR_CORRECTION]
    assert len(corr) == 1 and corr[0].field == "dot.year"
    assert r.field_confidence["dot.year"] == pytest.approx(0.98 * 0.65)


def test_ocr_week_digit() -> None:
    r = _parse("DOT4B2X3I23")
    assert (r.dot.week, r.dot.year) == (31, 2023)
    assert r.flags[0].field == "dot.week"


def test_stop_words_end_body() -> None:
    d = _parse("DOT 4B2X 342O XL").dot
    assert d.options_code is None and d.year == 2020
    d2 = _parse("DOT 4B2X 3423 XL M+S").dot
    assert d2.week == 34 and d2.raw == "DOT 4B2X 3423"
    d3 = _parse("DOT 4B2X XL", stop_words=["XL"]).dot
    assert d3.week is None


def test_tyre_old_flag_threshold() -> None:
    assert FlagCode.TYRE_OLD in _codes(_parse("DOT 4B2X 1018"))
    assert FlagCode.TYRE_OLD not in _codes(_parse("DOT 4B2X 3423"))
    assert TYRE_OLD_YEARS == 6.0


@pytest.mark.parametrize(
    "text", ["DOT", "DOT 12", "DOT ???", "DOT 4B2X", "DOT 4B2X 3/23", "DOT 1234567890123456789"]
)
def test_degraded_never_raises_and_flags(text: str) -> None:
    r = _parse(text)
    assert not r.has_date or r.dot.week is not None
    if not r.has_date:
        assert FlagCode.PARSE_AMBIGUOUS in _codes(r)
        assert r.dot.age_years is None


def test_age_helpers() -> None:
    assert production_date(53, 2023) == date(2023, 12, 31)
    assert production_date(1, 2023) == date(2023, 1, 1)
    assert age_years(1, 2020, date(2026, 1, 1)) == pytest.approx(5.99, abs=0.01)


@given(st.text(max_size=60))
def test_never_raises_on_any_text(text: str) -> None:
    parse_dot(text, reference_date=REF)


@given(st.text(alphabet="DOT0123456789 .:BXSIO-/", max_size=40))
def test_never_raises_dotlike(text: str) -> None:
    result = parse_dot(text, reference_date=REF)
    if result is not None and result.dot.week is not None:
        assert 1 <= result.dot.week <= 53


@pytest.mark.parametrize(
    "text",
    [
        "DOT 4B2X 205/55R16 91V",
        "DOT EH7L 195/65 R15 91H",
        "DOT 205/55 R16 91V",
        "DOT 4B2X 99 205/55R16 91V",
        "DOT 4B2X 225/45ZR17 94W",
        "DOT 4B2X P205/55R16 91V",
    ],
)
def test_dot_without_date_stops_before_the_size(text: str) -> None:
    r = _parse(text)
    assert not r.has_date
    assert r.dot.week is None and r.dot.year is None
    assert "/" not in text[r.span[0] : r.span[1]]
    assert FlagCode.PARSE_AMBIGUOUS in _codes(r)


@pytest.mark.parametrize("text", ["DOT 4B2X 345", "DOT 4B2X 345 XL", "DOT 4B2X 345 205/55R16 91V"])
def test_three_digit_tail_accepted_before_end_stop_word_or_size(text: str) -> None:
    r = _parse(text, stop_words=("XL",))
    assert (r.dot.week, r.dot.year) == (34, None)


def test_three_digit_token_followed_by_service_is_not_a_date() -> None:
    r = _parse("DOT 4B2X 345 91V")
    assert r.dot.week is None
    assert r.span[1] < len("DOT 4B2X 345 91V") - 3


def test_extra_four_digit_group_before_the_date_is_skipped() -> None:
    # Some TINs carry a 4-digit code before the date; "5504" has an impossible week, the date is "0725".
    d = _parse("DOT 110UT 5504 0725").dot
    assert (d.week, d.year) == (7, 2025)


def test_comma_between_dot_groups_does_not_end_the_code() -> None:
    d = _parse("DOT 11QUT , 0725").dot
    assert (d.week, d.year) == (7, 2025)


def test_valid_date_followed_by_four_digits_keeps_the_first_date() -> None:
    # "3423" is a valid week/year: a following 4-digit number (e.g. an approval code) is not part of the DOT.
    d = _parse("DOT 4B2X 3423 1234").dot
    assert (d.week, d.year) == (34, 2023)


def test_bad_week_without_a_following_group_is_still_flagged() -> None:
    r = _parse("DOT 110UT 5504")
    assert r.dot.week is None
    assert FlagCode.OUT_OF_RANGE in _codes(r)
