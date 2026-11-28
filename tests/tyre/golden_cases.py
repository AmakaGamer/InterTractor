"""Golden and failure cases for the L1 tyre-code parser (plan A-l1-parser, sections 3, 4, 6.2, 6.3).

Written from the spec as an oracle independent of the implementation. All cases assume
``reference_date = 2026-06-01``. Only fields the plan defines exactly are asserted; confidence numbers are not.

``fields`` keys are dotted paths on ``TyreResult.spec`` (``"dot.week"``, ``"width_mm"``...). Values compare with
``==`` (floats with a small tolerance). ``markings`` uses the printed values of ``TyreMarking``.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

REFERENCE_DATE = (2026, 6, 1)

# Flags that forbid status "ok" (plan 4.5).
BLOCKING_FLAGS = frozenset(
    {"ocr_correction", "parse_ambiguous", "dot_ambiguous", "out_of_range", "field_missing"}
)

UNSET: Any = object()  # "do not check"


@dataclass(frozen=True)
class Case:
    id: str
    text: str
    status: str | tuple[str, ...]
    normalized: Any = UNSET  # str | None | UNSET
    fields: dict[str, Any] = field(default_factory=dict)
    markings: list[str] | None = None  # exact, in TyreMarking declaration order; None = unchecked
    flags: tuple[str, ...] = ()  # flag codes that must be present
    flag_fields: dict[str, str] = field(default_factory=dict)  # code -> expected `field` of that flag
    spec_is_none: bool = False


def _base(**kw: Any) -> dict[str, Any]:
    return dict(kw)


V91 = _base(
    width_mm=205,
    aspect_ratio=55,
    construction="R",
    rim_in=16,
    load_index=91,
    load_kg=615,
    speed_symbol="V",
    speed_kmh=240,
    vehicle_class="P",
)

GOLDEN: list[Case] = [
    Case(
        "01_basic", "205/55 R16 91V", "ok", "205/55 R16 91V", V91 | {"zr": False, "speed_is_minimum": False}
    ),
    Case("02_no_space", "205/55R16 91V", "ok", "205/55 R16 91V", V91),
    Case("03_compact", "20555R16 91V", "ok", "205/55 R16 91V", V91),
    Case("04_lowercase", "205/55 r16 91v", "ok", "205/55 R16 91V", V91),
    Case("05_messy_spaces", "  205 / 55  R 16   91 V ", "ok", "205/55 R16 91V", V91),
    Case("06_missing_slash", "205 55 R16 91V", "ok", "205/55 R16 91V", V91),
    Case("07_p_prefix", "P205/55R16 91V", "ok", "P205/55 R16 91V", {"vehicle_class": "P", "width_mm": 205}),
    Case(
        "08_lt_dual",
        "LT245/75R16 120/116S",
        "ok",
        "LT245/75 R16 120/116S",
        {
            "vehicle_class": "LT",
            "width_mm": 245,
            "aspect_ratio": 75,
            "rim_in": 16,
            "load_index": 120,
            "load_index_dual": 116,
            "load_kg": 1400,
            "load_kg_dual": 1250,
            "speed_symbol": "S",
            "speed_kmh": 180,
        },
    ),
    Case(
        "09_commercial",
        "215/65 R16C 109/107T",
        "ok",
        "215/65 R16C 109/107T",
        {
            "vehicle_class": "C",
            "width_mm": 215,
            "aspect_ratio": 65,
            "rim_in": 16,
            "load_kg": 1030,
            "load_kg_dual": 975,
            "speed_symbol": "T",
            "speed_kmh": 190,
        },
    ),
    Case(
        "10_zr_with_symbol",
        "225/45ZR17 94Y",
        "ok",
        "225/45 ZR17 94Y",
        {
            "zr": True,
            "construction": "R",
            "load_kg": 670,
            "speed_symbol": "Y",
            "speed_kmh": 300,
            "speed_is_minimum": False,
        },
    ),
    Case(
        "11_paren_y",
        "225/45 ZR17 (94Y)",
        "ok",
        "225/45 ZR17 94(Y)",
        {"zr": True, "load_index": 94, "speed_symbol": "Y", "speed_kmh": 300, "speed_is_minimum": True},
    ),
    Case(
        "12_paren_y_xl",
        "255/35 ZR19 96(Y) XL",
        "ok",
        "255/35 ZR19 96(Y)",
        {"zr": True, "load_index": 96, "speed_symbol": "Y", "speed_is_minimum": True},
        markings=["XL"],
    ),
    Case(
        "13_xl",
        "245/40R18 97W XL",
        "ok",
        "245/40 R18 97W",
        {"load_kg": 730, "speed_symbol": "W", "speed_kmh": 270},
        markings=["XL"],
    ),
    Case(
        "14_xl_ms",
        "225/55 R17 101W XL M+S",
        "ok",
        "225/55 R17 101W",
        {"load_kg": 825},
        markings=["XL", "M+S"],
    ),
    Case(
        "15_rf_is_not_runflat",
        "205/60 R16 92H RF",
        "ok",
        "205/60 R16 92H",
        {"load_kg": 630, "speed_symbol": "H", "speed_kmh": 210},
        markings=["RF"],
    ),
    Case("16_rft_is_runflat", "225/45 R17 91W RFT", "ok", "225/45 R17 91W", {}, markings=["RUNFLAT"]),
    Case(
        "17_marking_order",
        "195/65R15 91T TUBELESS RADIAL M&S",
        "ok",
        "195/65 R15 91T",
        {},
        markings=["M+S", "TUBELESS", "RADIAL"],
    ),
    Case("18_3pmsf", "205/55R16 91V 3PMSF", "ok", "205/55 R16 91V", {}, markings=["3PMSF"]),
    Case("18b_marking_dedupe", "205/55R16 91V XL XL extra load", "ok", "205/55 R16 91V", {}, markings=["XL"]),
    Case(
        "19_dot",
        "205/55 R16 91V DOT 4B2X 3423",
        "ok",
        "205/55 R16 91V",
        V91
        | {
            "dot.plant_code": "4B",
            "dot.size_code": "2X",
            "dot.week": 34,
            "dot.year": 2023,
            "dot.age_years": 2.78,
        },
    ),
    Case(
        "20_dot_options",
        "205/55R16 91V DOT XXXX XXXX 3423",
        "ok",
        "205/55 R16 91V",
        {
            "dot.plant_code": "XX",
            "dot.size_code": "XX",
            "dot.options_code": "XXXX",
            "dot.week": 34,
            "dot.year": 2023,
        },
    ),
    Case(
        "21_dot_glued",
        "205/55R16 91V DOT4B2X3423",
        "ok",
        "205/55 R16 91V",
        {"dot.plant_code": "4B", "dot.size_code": "2X", "dot.week": 34, "dot.year": 2023},
    ),
    Case(
        "21b_dot_colon",
        "205/55R16 91V DOT: 4B2X 3423",
        "ok",
        "205/55 R16 91V",
        {"dot.week": 34, "dot.year": 2023},
    ),
    Case(
        "21c_dot_dotted",
        "205/55R16 91V D.O.T. 4B2X 3423",
        "ok",
        "205/55 R16 91V",
        {"dot.week": 34, "dot.year": 2023},
    ),
    Case(
        "22_dot_3digit",
        "205/55 R16 91V DOT 4B2X 345",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.week": 34, "dot.year": None, "dot.age_years": None},
        flags=("dot_ambiguous",),
    ),
    Case(
        "23_noise",
        "TYRE: 205/55R16 91V XL - made in Germany DOT 4B2X 3423",
        "ok",
        "205/55 R16 91V",
        {"width_mm": 205, "dot.week": 34, "dot.year": 2023},
        markings=["XL"],
    ),
    Case(
        "24_week_53",
        "205/55 R16 91V DOT 4B2X 5319",
        "ok",
        "205/55 R16 91V",
        {"dot.week": 53, "dot.year": 2019, "dot.age_years": 6.42},
        flags=("tyre_old",),
    ),
    Case(
        "25_ocr_width",
        "2O5/55 R16 91V",
        "low_confidence",
        "205/55 R16 91V",
        {"width_mm": 205},
        flags=("ocr_correction",),
        flag_fields={"ocr_correction": "width_mm"},
    ),
    Case(
        "26_ocr_load_I",
        "205/55 R16 9IV",
        "low_confidence",
        "205/55 R16 91V",
        {"load_index": 91, "load_kg": 615},
        flags=("ocr_correction",),
    ),
    Case(
        "27_ocr_rim",
        "205/55 RI6 91V",
        "low_confidence",
        "205/55 R16 91V",
        {"rim_in": 16},
        flags=("ocr_correction",),
    ),
    Case(
        "28_ocr_load_B",
        "205/55 R16 B1V",
        "low_confidence",
        "205/55 R16 81V",
        {"load_index": 81, "load_kg": 462},
        flags=("ocr_correction",),
    ),
    Case(
        "29_ocr_speed_5",
        "205/55 R16 88 5",
        "low_confidence",
        "205/55 R16 88S",
        {"load_index": 88, "load_kg": 560, "speed_symbol": "S", "speed_kmh": 180},
        flags=("ocr_correction",),
    ),
    Case(
        "30_ocr_dot_week",
        "205/55 R16 91V DOT 4B2X 3O23",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.week": 30, "dot.year": 2023},
        flags=("ocr_correction",),
    ),
    Case(
        "31_missing_speed",
        "205/55 R16 91",
        "low_confidence",
        "205/55 R16 91",
        {"load_index": 91, "load_kg": 615, "speed_symbol": None, "speed_kmh": None},
        flags=("field_missing",),
        flag_fields={"field_missing": "speed_symbol"},
    ),
    Case(
        "32_size_only",
        "205/55 R16",
        "low_confidence",
        "205/55 R16",
        {"width_mm": 205, "load_index": None, "speed_symbol": None},
        flags=("field_missing",),
    ),
    Case(
        "33_zr_low_speed",
        "225/45 ZR17 91H",
        "low_confidence",
        UNSET,
        {"zr": True, "speed_symbol": "H"},
        flags=("parse_ambiguous",),
    ),
    Case(
        "34_zr_no_symbol",
        "225/45 ZR17",
        "low_confidence",
        "225/45 ZR17",
        {"zr": True, "speed_symbol": None, "speed_kmh": 240, "speed_is_minimum": True},
        flags=("field_missing",),
    ),
    Case(
        "35_load_135",
        "205/55 R16 135V",
        "low_confidence",
        UNSET,
        {"load_kg": None, "speed_symbol": "V"},
        flags=("out_of_range",),
    ),
    Case(
        "35b_load_59", "205/55 R16 59V", "low_confidence", UNSET, {"load_kg": None}, flags=("out_of_range",)
    ),
    Case(
        "35c_load_131", "205/55 R16 131V", "low_confidence", UNSET, {"load_kg": None}, flags=("out_of_range",)
    ),
    Case(
        "36_width_203",
        "203/55 R16 91V",
        "low_confidence",
        UNSET,
        {"width_mm": 203},
        flags=("parse_ambiguous",),
    ),
    Case(
        "37_width_905",
        "905/55 R16 91V",
        "low_confidence",
        UNSET,
        {"width_mm": None, "rim_in": 16},
        flags=("out_of_range",),
    ),
    Case(
        "37b_rim_31",
        "205/55 R31 91V",
        "low_confidence",
        UNSET,
        {"rim_in": None, "width_mm": 205},
        flags=("out_of_range",),
    ),
    Case(
        "37c_rim_07",
        "205/55 R07 91V",
        "low_confidence",
        UNSET,
        {"rim_in": None, "width_mm": 205},
        flags=("out_of_range",),
    ),
    Case(
        "37d_aspect_15",
        "205/15 R16 91V",
        "low_confidence",
        UNSET,
        {"aspect_ratio": None, "width_mm": 205},
        flags=("out_of_range",),
    ),
    Case(
        "37e_bad_speed_symbol",
        "205/55 R16 91X",
        "low_confidence",
        UNSET,
        {"speed_symbol": None, "speed_kmh": None, "load_index": 91},
        flags=("out_of_range",),
    ),
    Case(
        "38_hyphen_diagonal",
        "205/55-16 91V",
        "low_confidence",
        "205/55 D16 91V",
        {"construction": "D"},
        flags=("parse_ambiguous",),
    ),
    Case(
        "38b_no_construction",
        "205/55 16 91V",
        "low_confidence",
        "205/55 16 91V",
        {"construction": None, "rim_in": 16},
        flags=("field_missing",),
    ),
    Case(
        "38c_no_aspect",
        "195 R15 91T",
        "low_confidence",
        "195 R15 91T",
        {"width_mm": 195, "aspect_ratio": None, "rim_in": 15},
        flags=("field_missing",),
        flag_fields={"field_missing": "aspect_ratio"},
    ),
    Case(
        "38d_dual_reversed",
        "205/55 R16 98/100V",
        "low_confidence",
        UNSET,
        {"load_index": 98, "load_index_dual": 100},
        flags=("parse_ambiguous",),
    ),
    Case(
        "38e_paren_non_y",
        "225/45 R17 (91W)",
        "low_confidence",
        "225/45 R17 91W",
        {"speed_symbol": "W", "speed_is_minimum": False},
        flags=("parse_ambiguous",),
    ),
    Case(
        "39_two_sizes",
        "205/55R16 91V 225/45R17 94W",
        "low_confidence",
        "205/55 R16 91V",
        {"width_mm": 205, "rim_in": 16},
        flags=("parse_ambiguous",),
    ),
    Case(
        "40_lt_and_c_conflict",
        "LT215/75R15C 100/97S",
        "low_confidence",
        UNSET,
        {"vehicle_class": "LT", "width_mm": 215},
        flags=("parse_ambiguous",),
    ),
    Case(
        "40b_temporary",
        "T125/70D16 96M",
        "ok",
        "T125/70 D16 96M",
        {"vehicle_class": "T", "construction": "D", "load_kg": 710, "speed_symbol": "M", "speed_kmh": 130},
    ),
    Case(
        "40c_half_inch_rim",
        "225/70 R19.5 128/126M",
        "ok",
        "225/70 R19.5 128/126M",
        {"rim_in": 19.5, "load_kg": 1800, "load_kg_dual": 1700, "speed_kmh": 130},
    ),
    Case("41_fullwidth_digit", "２０５/55 R16 91V", "ok", "205/55 R16 91V", V91),  # noqa: RUF001
    Case(
        "42_week_54",
        "205/55 R16 91V DOT 4B2X 5423",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.week": None, "dot.age_years": None},
        flags=("out_of_range",),
        flag_fields={"out_of_range": "dot.week"},
    ),
    Case(
        "42b_week_00",
        "205/55 R16 91V DOT 4B2X 0023",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.week": None, "dot.age_years": None},
        flags=("out_of_range",),
        flag_fields={"out_of_range": "dot.week"},
    ),
    Case(
        "43_future_year",
        "205/55 R16 91V DOT 4B2X 3499",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.age_years": None},
        flags=("out_of_range",),
    ),
    Case(
        "44_old_tyre",
        "205/60 R15 91H DOT 4B2X 0510",
        "ok",
        "205/60 R15 91H",
        {"dot.week": 5, "dot.year": 2010, "dot.age_years": 16.34},
        flags=("tyre_old",),
    ),
    Case(
        "45_dot_too_few_digits",
        "205/55 R16 91V DOT 4B2X 34",
        "low_confidence",
        "205/55 R16 91V",
        {"dot.week": None, "dot.year": None, "dot.age_years": None},
        flags=("parse_ambiguous",),
    ),
    Case("46_bare_date_is_not_dot", "205/55 R16 91V 3423", "ok", "205/55 R16 91V", {"dot": None}),
    Case(
        "47_unknown_tokens_ignored",
        "MICHELIN PILOT SPORT 205/55 R16 91V",
        "ok",
        "205/55 R16 91V",
        V91,
        markings=[],
    ),
]

# DOT-only (orchestrator resolution D3): low_confidence + partial spec, size fields None, FIELD_MISSING(size).
DOT_ONLY: list[Case] = [
    Case(
        "dot_only",
        "DOT 4B2X 3423",
        "low_confidence",
        None,
        {
            "width_mm": None,
            "aspect_ratio": None,
            "rim_in": None,
            "load_index": None,
            "speed_symbol": None,
            "dot.plant_code": "4B",
            "dot.size_code": "2X",
            "dot.week": 34,
            "dot.year": 2023,
            "dot.age_years": 2.78,
        },
        flags=("field_missing",),
        flag_fields={"field_missing": "size"},
    ),
]

# Tolerant variant: "D0T" (zero) may be flagged or not; only the decoded date is fixed.
LENIENT: list[Case] = [
    Case(
        "dot_zero_keyword",
        "205/55 R16 91V D0T 4B2X 3423",
        ("ok", "low_confidence"),
        "205/55 R16 91V",
        {"dot.week": 34, "dot.year": 2023},
    ),
]

# Failures: unmeasurable, spec may be None, reason non-empty, never raises, transcription kept.
FAILURES: list[Case] = [
    Case(fid, text, "unmeasurable", spec_is_none=False)
    for fid, text in [
        ("empty", ""),
        ("whitespace", "   "),
        ("tabs_newlines", "\t\n \r\n"),
        ("garbage", "garbage"),
        ("hello", "hello world 123"),
        ("dot_alone", "DOT"),
        ("rim_only", "R16"),
        ("service_only", "91V"),
        ("no_rim", "205/55"),
        ("bare_date", "3423"),
        ("inch_size", "7.00-16"),
        ("flotation", "31x10.5R15"),
        ("too_long_junk", "A" * 513),
        ("too_long_valid_prefix", "205/55 R16 91V " + "x" * 600),
        ("nul_bytes", "\x00\x00\x00"),
        ("emoji", "\U0001f697\U0001f6de\U0001f525"),
        ("rtl", "مرحبا שלום"),
        ("punctuation", "///---...((((("),
        ("digits_only", "1234567890"),
    ]
]

# Inputs that must never raise nor produce an invalid result (no status expectation).
NEVER_RAISE: list[str] = [
    "205/55 R16 91V\x00",
    "205/55 R16 91V‮",
    "﻿205/55 R16 91V",
    "205/55 R16 91V" * 30,
    "9" * 400,
    "R" * 400,
    "(" * 300 + "Y" + ")" * 300,
    "DOT " + "4B2X" * 100,
    "205/55 R16 91V DOT " + "0" * 300,
    "\U0001f697 205/55 R16 91V \U0001f697",
    "-" * 500,
    "/" * 500,
    "1/2/3/4/5/6/7/8/9",
]
