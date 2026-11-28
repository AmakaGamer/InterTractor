"""Tests for the raw tyre-code grammar (plan A-l1-parser step 3). No tables, no status policy."""

from __future__ import annotations

import time
from datetime import date

import pytest

from rodi.contracts import FlagCode, TyreMarking
from rodi.tyre.grammar import MAX_INPUT_CHARS, ParsedFields, parse_fields, preprocess

REF = date(2026, 6, 1)


def parse(text: str) -> ParsedFields:
    return parse_fields(text, reference_date=REF)


def core(p: ParsedFields) -> tuple[object, ...]:
    return (p.width_mm, p.aspect_ratio, p.construction, p.rim_in, p.load_index, p.speed_symbol)


def flag_fields(p: ParsedFields, code: FlagCode) -> list[str | None]:
    return [f.field for f in p.flags if f.code is code]


BASIC = (205, 55, "R", 16, 91, "V")


@pytest.mark.parametrize(
    "text",
    [
        "205/55 R16 91V",
        "205/55R16 91V",
        "20555R16 91V",
        "205/55 r16 91v",
        "  205 / 55  R 16   91 V ",
        "205 55 R16 91V",
        "２０５/55 R16 91V",  # noqa: RUF001
    ],
)
def test_basic_size_variants_read_the_same_fields(text: str) -> None:
    p = parse(text)
    assert core(p) == BASIC
    assert p.size_found and not p.zr and not p.flags


def test_missing_slash_and_compact_are_loose_format_without_flags() -> None:
    assert parse("205 55 R16 91V").loose_format
    assert parse("20555R16 91V").loose_format
    assert not parse("205/55 R16 91V").loose_format


@pytest.mark.parametrize(
    ("text", "prefix", "code"),
    [
        ("P205/55R16 91V", "P", "P"),
        ("LT245/75R16 120/116S", "LT", "LT"),
        ("T125/70D16 96M", "T", "T"),
        ("lt245/75r16 120/116s", "LT", "LT"),
        ("205/55R16 91V", None, None),
    ],
)
def test_prefix_and_vehicle_class_code(text: str, prefix: str | None, code: str | None) -> None:
    p = parse(text)
    assert (p.prefix, p.vehicle_class_code) == (prefix, code)
    assert p.width_mm is not None


def test_commercial_suffix_glued_and_spaced() -> None:
    glued = parse("215/65 R16C 109/107T")
    spaced = parse("215/65 R16 C 109/107T")
    for p in (glued, spaced):
        assert p.commercial and p.vehicle_class_code == "C"
        assert (p.rim_in, p.load_index, p.load_index_dual, p.speed_symbol) == (16, 109, 107, "T")


def test_brand_starting_with_c_is_not_commercial_suffix() -> None:
    p = parse("205/55 R16 91V CONTINENTAL")
    assert not p.commercial
    assert p.unknown_tokens == ("CONTINENTAL",)


def test_prefix_conflicting_with_commercial_suffix_is_flagged() -> None:
    p = parse("LT215/75R15C 100/97S")
    assert p.vehicle_class_code == "LT" and p.commercial
    assert flag_fields(p, FlagCode.PARSE_AMBIGUOUS) == ["vehicle_class"]


def test_zr_glued_is_construction_r_with_zr_flag_and_not_a_digit() -> None:
    p = parse("225/45ZR17 94Y")
    assert (p.width_mm, p.aspect_ratio, p.construction, p.zr, p.rim_in) == (225, 45, "R", True, 17)
    assert (p.load_index, p.speed_symbol, p.speed_in_parentheses) == (94, "Y", False)
    assert not p.flags


def test_zr_spaced_and_lowercase() -> None:
    assert parse("225/45 ZR17 94Y").zr
    assert parse("225/45 zr 17 94y").zr


def test_zr_without_service_has_no_symbol() -> None:
    p = parse("225/45 ZR17")
    assert p.zr and p.load_index is None and p.speed_symbol is None


@pytest.mark.parametrize("text", ["225/45 ZR17 (94Y)", "225/45 ZR17 94(Y)"])
def test_parenthesised_y_forms(text: str) -> None:
    p = parse(text)
    assert (p.load_index, p.speed_symbol, p.speed_in_parentheses) == (94, "Y", True)
    assert not p.flags


def test_parenthesised_y_alone() -> None:
    p = parse("255/35 ZR19 (Y)")
    assert (p.load_index, p.speed_symbol, p.speed_in_parentheses) == (None, "Y", True)


def test_parenthesised_non_y_symbol_is_ambiguous() -> None:
    p = parse("225/45 R17 (91W)")
    assert (p.load_index, p.speed_symbol, p.speed_in_parentheses) == (91, "W", True)
    assert flag_fields(p, FlagCode.PARSE_AMBIGUOUS) == ["speed_symbol"]


def test_dual_load_index() -> None:
    p = parse("LT245/75R16 120/116S")
    assert (p.load_index, p.load_index_dual, p.speed_symbol) == (120, 116, "S")
    p2 = parse("205/55 R16 104/102R")
    assert (p2.load_index, p2.load_index_dual, p2.speed_symbol) == (104, 102, "R")


def test_dual_load_reversed_is_kept_as_read() -> None:
    p = parse("205/55 R16 98/100V")
    assert (p.load_index, p.load_index_dual) == (98, 100)


def test_half_inch_rim() -> None:
    p = parse("225/70 R19.5 128/126M")
    assert (p.rim_in, p.load_index, p.load_index_dual, p.speed_symbol) == (19.5, 128, 126, "M")


def test_two_digit_and_three_digit_load_and_symbol_a8() -> None:
    assert parse("205/55 R16 91").load_index == 91
    assert parse("205/55 R16 135V").load_index == 135
    assert parse("125/70 D16 96A8").speed_symbol == "A8"


def test_symbol_only_and_load_only() -> None:
    assert (parse("205/55 R16 V").load_index, parse("205/55 R16 V").speed_symbol) == (None, "V")
    p = parse("205/55 R16 91")
    assert (p.load_index, p.speed_symbol) == (91, None)


def test_size_without_service() -> None:
    p = parse("205/55 R16")
    assert p.size_found and p.service_span is None and p.load_index is None


def test_hyphen_construction_maps_to_diagonal_and_is_ambiguous() -> None:
    p = parse("205/55-16 91V")
    assert p.construction == "D" and not p.zr
    assert flag_fields(p, FlagCode.PARSE_AMBIGUOUS) == ["construction"]


def test_no_construction_letter_is_field_missing() -> None:
    p = parse("205/55 16 91V")
    assert (p.construction, p.rim_in, p.speed_symbol) == (None, 16, "V")
    assert flag_fields(p, FlagCode.FIELD_MISSING) == ["construction"]


def test_no_aspect_is_field_missing() -> None:
    p = parse("195 R15 91T")
    assert (p.width_mm, p.aspect_ratio, p.rim_in, p.load_index) == (195, None, 15, 91)
    assert flag_fields(p, FlagCode.FIELD_MISSING) == ["aspect_ratio"]


def test_out_of_range_values_are_read_not_judged() -> None:
    p = parse("905/15 R31 91V")
    assert (p.width_mm, p.aspect_ratio, p.rim_in) == (905, 15, 31)


def test_two_sizes_first_wins_and_is_ambiguous() -> None:
    p = parse("205/55R16 91V 225/45R17 94W")
    assert core(p) == BASIC and p.extra_sizes == 1
    assert flag_fields(p, FlagCode.PARSE_AMBIGUOUS) == ["size"]


def test_size_followed_directly_by_second_size_does_not_steal_service() -> None:
    p = parse("205/55R16 225/45R17 94W")
    assert (p.load_index, p.load_index_dual, p.speed_symbol) == (None, None, None)


def test_noise_and_brand_prefix_ignored() -> None:
    p = parse("TYRE: 205/55R16 91V XL - made in Germany DOT 4B2X 3423")
    assert core(p) == BASIC and p.markings == (TyreMarking.XL,)
    assert p.unknown_tokens == ("TYRE", "made", "in", "Germany")
    assert parse("MICHELIN PILOT SPORT 205/55 R16 91V").unknown_tokens == ("MICHELIN", "PILOT", "SPORT")


@pytest.mark.parametrize(
    ("text", "expected"),
    [
        ("205/55R16 91V XL", [TyreMarking.XL]),
        ("205/55R16 91V EXTRA LOAD", [TyreMarking.XL]),
        ("205/55R16 91VXL", [TyreMarking.XL]),
        ("205/55R16 91V RF", [TyreMarking.RF]),
        ("205/55R16 91V reinforced", [TyreMarking.REINFORCED_SIDEWALL]),
        ("205/55R16 91V RFT", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V ROF", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V SSR", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V ZP", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V DSST", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V RUN FLAT", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V RUNFLAT", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V ZERO PRESSURE", [TyreMarking.RUN_FLAT]),
        ("205/55R16 91V M+S", [TyreMarking.M_S]),
        ("205/55R16 91V M&S", [TyreMarking.M_S]),
        ("205/55R16 91V M/S", [TyreMarking.M_S]),
        ("205/55R16 91V MS", [TyreMarking.M_S]),
        ("205/55R16 91V M S", [TyreMarking.M_S]),
        ("205/55R16 91V 3PMSF", [TyreMarking.THREE_PMSF]),
        ("205/55R16 91V 3 PMSF", [TyreMarking.THREE_PMSF]),
        ("205/55R16 91V TUBELESS", [TyreMarking.TUBELESS]),
        ("205/55R16 91V TT", [TyreMarking.TUBE_TYPE]),
        ("205/55R16 91V TUBE TYPE", [TyreMarking.TUBE_TYPE]),
        ("205/55R16 91V RADIAL", [TyreMarking.RADIAL]),
        ("205/55R16 91V FR", [TyreMarking.FR]),
        ("205/55R16 91V FRP", [TyreMarking.FR]),
        ("205/55R16 91V EV", [TyreMarking.ELECTRIC]),
        ("205/55R16 91V", []),
    ],
)
def test_marking_alternatives(text: str, expected: list[TyreMarking]) -> None:
    p = parse(text)
    assert list(p.markings) == expected
    assert core(p) == BASIC


def test_markings_are_deduped_and_in_enum_order() -> None:
    p = parse("195/65R15 91T TUBELESS RADIAL M&S XL XL extra load")
    assert p.markings == (TyreMarking.XL, TyreMarking.M_S, TyreMarking.TUBELESS, TyreMarking.RADIAL)
    assert p.unknown_tokens == ()


def test_rf_is_not_runflat_and_rft_is_not_rf() -> None:
    assert parse("205/60 R16 92H RF").markings == (TyreMarking.RF,)
    assert parse("205/60 R16 92H RFT").markings == (TyreMarking.RUN_FLAT,)


def test_marking_letters_are_not_mistaken_for_a_speed_symbol() -> None:
    for tail in ("XL", "M+S", "RADIAL", "RFT"):
        assert parse(f"205/55 R16 {tail}").speed_symbol is None


def test_dot_is_parsed_masked_and_stops_at_markings() -> None:
    p = parse("205/55 R16 91V DOT 4B2X 3423 XL")
    assert p.dot is not None and (p.dot.dot.week, p.dot.dot.year) == (34, 2023)
    assert core(p) == BASIC and p.markings == (TyreMarking.XL,)
    assert p.unknown_tokens == ()


def test_dot_before_size_and_glued() -> None:
    p = parse("DOT4B2X3423 205/55R16 91V")
    assert p.dot is not None and p.dot.dot.week == 34
    assert core(p) == BASIC


def test_dot_only_has_no_size() -> None:
    p = parse("DOT 4B2X 3423")
    assert not p.size_found and p.dot is not None and p.dot.has_date


def test_bare_date_is_not_a_dot() -> None:
    p = parse("205/55 R16 91V 3423")
    assert p.dot is None and core(p) == BASIC
    assert p.unknown_tokens == ("3423",)


@pytest.mark.parametrize(
    ("text", "field", "expected"),
    [
        ("2O5/55 R16 91V", "width_mm", 205),
        ("205/5S R16 91V", "aspect_ratio", 55),
        ("205/55 RI6 91V", "rim_in", 16),
        ("205/55 R16 9IV", "load_index", 91),
        ("205/55 R16 B1V", "load_index", 81),
    ],
)
def test_ocr_digit_corrections_are_flagged_with_field_paths(text: str, field: str, expected: int) -> None:
    p = parse(text)
    assert getattr(p, field) == expected
    assert flag_fields(p, FlagCode.OCR_CORRECTION) == [field]


def test_ocr_symbol_digit_five_becomes_s() -> None:
    p = parse("205/55 R16 88 5")
    assert (p.load_index, p.speed_symbol) == (88, "S")
    assert flag_fields(p, FlagCode.OCR_CORRECTION) == ["speed_symbol"]


def test_ocr_symbol_zero_and_one() -> None:
    assert parse("205/55 R16 88 0").speed_symbol == "Q"
    assert parse("205/55 R16 88 1").speed_symbol == "L"


def test_strict_match_is_never_corrected() -> None:
    p = parse("205/55 R16 91S")
    assert (p.load_index, p.speed_symbol) == (91, "S") and not p.flags
    assert parse("205/55 R16 91L").speed_symbol == "L"


def test_uppercase_l_in_digit_slot_is_not_repaired() -> None:
    assert not parse("2L5/55 R16 91V").size_found


def test_tolerant_pass_requires_mostly_real_digits() -> None:
    assert not parse("OIL/55 R16 91V").size_found
    assert not parse("SSS BBB 55").size_found


def test_unknown_speed_symbol_is_kept_raw() -> None:
    assert parse("205/55 R16 91X").speed_symbol == "X"


def test_spans_index_into_preprocessed_text() -> None:
    p = parse("205/55 R16 91V")
    assert p.size_span is not None and p.service_span is not None
    assert p.text[slice(*p.size_span)] == "205/55 R16"
    assert p.text[slice(*p.service_span)] == "91V"


def test_preprocess_folds_unicode_and_strips_control_chars() -> None:
    assert preprocess("205/55– R16\x00‮  91V\t") == "205/55- R16 91V"  # noqa: RUF001


@pytest.mark.parametrize(
    "text",
    [
        "",
        "   ",
        "garbage",
        "hello world 123",
        "R16",
        "91V",
        "205/55",
        "3423",
        "1234567890",
        "DOT",
        "///---...(((((",
    ],
)
def test_text_without_size_reports_no_size(text: str) -> None:
    p = parse(text)
    assert not p.size_found and not p.too_long and not p.non_metric
    assert p.width_mm is None and p.markings == ()


@pytest.mark.parametrize("text", ["7.00-16", "31x10.5R15", "31 x 10.50 R15"])
def test_non_metric_sizes_are_detected(text: str) -> None:
    p = parse(text)
    assert p.non_metric and not p.size_found


def test_non_metric_not_set_when_metric_size_present() -> None:
    assert not parse("205/55 R16 91V").non_metric


def test_overlong_input_is_rejected_before_matching() -> None:
    p = parse("205/55 R16 91V " + "x" * MAX_INPUT_CHARS)
    assert p.too_long and not p.size_found and p.text == ""


@pytest.mark.parametrize(
    "text",
    [
        "\x00\x00\x00",
        "\U0001f697\U0001f6de",
        "مرحبا שלום",
        "9" * 400,
        "R" * 400,
        "(" * 200 + "Y" + ")" * 200,
        "DOT " + "4B2X" * 100,
        "205/55 R16 91V DOT " + "0" * 300,
        "-" * 500,
        "/" * 500,
        " " * 500 + "205/55 R16",
        "1/2/3/4/5/6/7/8/9",
        "205/55 R16 91V" * 30,
    ],
)
def test_adversarial_inputs_never_raise_and_finish_fast(text: str) -> None:
    start = time.perf_counter()
    p = parse(text)
    assert time.perf_counter() - start < 0.5
    assert isinstance(p, ParsedFields)


def test_hundred_thousand_chars_finish_under_half_a_second() -> None:
    text = "205/55 R16 91V " * 7000
    assert len(text) > 100_000
    start = time.perf_counter()
    p = parse(text)
    assert time.perf_counter() - start < 0.5
    assert p.too_long


def test_same_input_same_result() -> None:
    assert parse("205/55R16 91V XL DOT 4B2X 3423") == parse("205/55R16 91V XL DOT 4B2X 3423")
