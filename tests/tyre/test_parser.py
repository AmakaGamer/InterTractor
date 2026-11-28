"""Assembly, policy and wiring tests for the L1 parser (golden oracle lives in test_golden.py)."""

from __future__ import annotations

from datetime import date
from unittest import mock

import pytest

import rodi.tyre as tyre
from rodi.contracts import Construction, Status, TyreCodeResult, TyreMarking, TyreSpec, VehicleClass
from rodi.tyre import policy

REF = date(2026, 6, 1)


def run(text: str) -> TyreCodeResult:
    return tyre.parse_tyre_code(text, element_id="t_001", reference_date=REF)


def test_exports_and_no_read_sidewall() -> None:
    assert not hasattr(tyre, "read_sidewall")
    assert tyre.load_kg(91) == 615 and tyre.speed_kmh("V") == 240


def test_confidence_is_computed_from_evidence_not_constant() -> None:
    clean = run("205/55 R16 91V")
    corrected = run("2O5/55 R16 91V")
    missing = run("205/55 R16")
    assert clean.confidence > corrected.confidence
    assert clean.confidence > missing.confidence
    assert clean.status is Status.OK
    assert policy.OK_MIN_CONFIDENCE <= clean.confidence <= 1.0


def test_field_confidence_keys_are_spec_paths() -> None:
    result = run("205/55 R16 91V DOT 4B2X 3423")
    assert {"width_mm", "load_kg", "speed_kmh", "dot.week", "dot.year"} <= set(result.field_confidence)
    assert result.field_confidence["load_kg"] == result.field_confidence["load_index"]


def test_out_of_range_values_are_never_clamped() -> None:
    result = run("905/55 R16 91V")
    assert result.spec is not None and result.spec.width_mm is None
    assert result.status is Status.LOW_CONFIDENCE


def test_meta_records_reference_date() -> None:
    result = run("205/55 R16 91V DOT 4B2X 3423")
    assert result.meta.extra["reference_date"] == "2026-06-01"
    assert result.spec is not None and result.spec.dot is not None
    assert result.spec.dot.reference_date == REF


def test_render_normalized_variants() -> None:
    spec = TyreSpec(
        raw="x", width_mm=225, aspect_ratio=45, construction=Construction.RADIAL, zr=True, rim_in=17,
        load_index=94, speed_symbol="Y", speed_is_minimum=True, vehicle_class=VehicleClass.PASSENGER,
    )  # fmt: skip
    assert tyre.render_normalized(spec) == "225/45 ZR17 94(Y)"
    assert tyre.render_normalized(TyreSpec(raw="x")) is None
    lt = spec.model_copy(
        update={"vehicle_class": VehicleClass.LIGHT_TRUCK, "zr": False, "speed_is_minimum": False}
    )
    assert tyre.render_normalized(lt) == "LT225/45 R17 94Y"


@pytest.mark.parametrize("text", ["", "   ", "garbage", "\x00", "9" * 600])
def test_degraded_input_is_unmeasurable_with_reason(text: str) -> None:
    result = run(text)
    assert result.status is Status.UNMEASURABLE
    assert result.reason and result.needs_verification and result.spec is None


def test_internal_failure_becomes_error_result() -> None:
    with mock.patch("rodi.tyre.parser.decode_tyre_text", side_effect=RuntimeError("boom")):
        result = tyre.parse_tyre_code("205/55 R16 91V", element_id="t_002")
    assert result.status is Status.ERROR
    assert result.reason and "boom" not in result.reason


def test_dot_only_is_low_confidence_with_partial_spec() -> None:
    result = run("DOT 4B2X 3423")
    assert result.status is Status.LOW_CONFIDENCE
    assert result.spec is not None and result.spec.normalized is None
    assert result.spec.dot is not None and result.spec.dot.week == 34


@pytest.mark.parametrize(
    "text",
    ["DOT 4B2X 205/55R16 91V", "DOT EH7L 195/65 R15 91H", "DOT 205/55 R16 91V", "DOT 4B2X 99 205/55R16 91V"],
)
def test_dot_without_date_keeps_size_and_service(text: str) -> None:
    r = run(text)
    spec = r.spec
    assert spec is not None and spec.width_mm is not None
    assert spec.load_index in (91,) and spec.speed_symbol in ("V", "H")
    assert spec.dot is None or spec.dot.week is None
    assert r.status is not Status.OK  # the DOT could not be read: verify


@pytest.mark.parametrize(
    "text",
    [
        "XL 91V 205/55R16",
        "205/55 R16 XL 91V",
        "205/55 R16 RADIAL 91V",
        "205/55R16,91V",
        "205/55R16-91V",
    ],
)
def test_service_description_not_directly_after_size(text: str) -> None:
    r = run(text)
    assert r.spec is not None
    assert (r.spec.load_index, r.spec.speed_symbol) == (91, "V"), text
    assert r.status is Status.OK, (text, r.flags)


def test_several_distinct_service_descriptions_are_ambiguous_and_none_chosen() -> None:
    r = run("205/55R16, 91V and 94W")
    assert r.spec is not None and r.spec.load_index is None and r.spec.speed_symbol is None
    assert r.status is not Status.OK


@pytest.mark.parametrize("text", ["LT 265/70 R17 121/118S", "LT265/70R17 121/118S"])
def test_lt_prefix_with_space(text: str) -> None:
    r = run(text)
    assert r.spec is not None and r.spec.vehicle_class is VehicleClass.LIGHT_TRUCK


def test_brand_letters_before_size_do_not_become_a_prefix() -> None:
    r = run("GT 205/55 R16 91V")
    assert r.spec is not None and r.spec.vehicle_class is VehicleClass.PASSENGER


def test_surrogate_text_is_sanitised() -> None:
    r = tyre.parse_tyre_code("\ud800", element_id="x", reference_date=REF)
    assert r.status is Status.UNMEASURABLE


def test_nonmetric_reason_kept_on_dot_only_path() -> None:
    r = run("31x10.50 R15 LT 109Q DOT 4B2X 3423")
    assert any("non-metric" in f.message for f in r.flags)
    assert r.status is Status.LOW_CONFIDENCE


@pytest.mark.parametrize(
    "text",
    [
        "205/55R16 91V DOT 4B2X 3423 DOT 4B2X 1020",
        "205/55R16 91W (Y)",
        "225/45R17 94W ZR",
    ],
)
def test_conflicting_leftovers_are_not_ok(text: str) -> None:
    assert run(text).status is not Status.OK


def test_same_dot_twice_is_fine() -> None:
    assert run("205/55R16 91V DOT 4B2X 3423 DOT 4B2X 3423").status is Status.OK


def test_tl_marking_is_tubeless() -> None:
    r = run("205/55R16 91V TL")
    assert r.spec is not None and r.spec.markings and r.spec.markings == [TyreMarking.TUBELESS]


def test_glued_digit_symbol_is_split_with_ocr_flag() -> None:
    r = run("205/55R16 915")
    assert r.spec is not None and (r.spec.load_index, r.spec.speed_symbol) == (91, "S")
    assert any(f.code.value == "ocr_correction" for f in r.flags)
    assert r.status is not Status.OK


def test_valid_three_digit_load_is_not_split() -> None:
    r = run("265/70R17 104/102R")
    assert r.spec is not None and r.spec.load_index == 104
    r2 = run("265/70R17 110")
    assert r2.spec is not None and r2.spec.load_index == 110 and r2.spec.speed_symbol is None
