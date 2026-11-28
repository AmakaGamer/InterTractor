"""Tests for rodi.tyre.normalize (position-aware OCR confusions)."""

from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

from rodi.contracts import FlagCode
from rodi.tyre.normalize import OCR_CONFIDENCE_FACTOR, correct_digits, correct_speed_symbol

SPEED = frozenset("ABCDEFGJKLMNPQRSTUHVWYZ")  # includes L, Q, S; excludes B? (B is NOT valid; removed below)
SPEED = SPEED - {"B", "I", "O"}


@pytest.mark.parametrize(
    ("observed", "expected"),
    [
        ("O", "0"),
        ("o", "0"),
        ("I", "1"),
        ("l", "1"),
        ("i", "1"),
        ("|", "1"),
        ("S", "5"),
        ("s", "5"),
        ("B", "8"),
        ("Z", "2"),
        ("z", "2"),
    ],
)
def test_digit_confusions_each_flagged(observed: str, expected: str) -> None:
    result = correct_digits(observed, field="width_mm")
    assert result is not None
    assert result.value == expected
    assert [f.code for f in result.flags] == [FlagCode.OCR_CORRECTION]
    assert result.flags[0].field == "width_mm"
    assert result.flags[0].message == f"{observed}->{expected} at width_mm"


def test_clean_digits_untouched_and_unflagged() -> None:
    result = correct_digits("2055", field="width_mm")
    assert result is not None
    assert result.value == "2055"
    assert result.flags == ()
    assert result.confidence_factor == 1.0


def test_multiple_corrections_compound_confidence() -> None:
    result = correct_digits("2O5", field="width_mm")
    assert result is not None and result.value == "205" and result.n_corrections == 1
    two = correct_digits("2OO", field="aspect_ratio")
    assert two is not None and two.value == "200" and two.n_corrections == 2
    assert two.confidence_factor == pytest.approx(OCR_CONFIDENCE_FACTOR**2)


@pytest.mark.parametrize("never", ["L", "G", "T", "R", "X", "8L", "2G5", "2T5", "A"])
def test_digit_slot_never_corrects(never: str) -> None:
    assert correct_digits(never, field="rim_in") is None


def test_digit_slot_empty_is_none() -> None:
    assert correct_digits("", field="rim_in") is None


@pytest.mark.parametrize(("observed", "expected"), [("5", "S"), ("0", "Q"), ("1", "L")])
def test_speed_symbol_repairs(observed: str, expected: str) -> None:
    result = correct_speed_symbol(observed, SPEED)
    assert result is not None
    assert result.value == expected
    assert result.flags[0].code is FlagCode.OCR_CORRECTION
    assert result.flags[0].field == "speed_symbol"


@pytest.mark.parametrize("symbol", ["S", "Q", "L", "V"])
def test_valid_symbol_never_changed(symbol: str) -> None:
    result = correct_speed_symbol(symbol, SPEED)
    assert result is not None and result.value == symbol and result.flags == ()


def test_speed_symbol_8_is_never_b() -> None:
    assert correct_speed_symbol("8", SPEED | {"B"}) is None


def test_speed_symbol_repair_target_must_be_valid() -> None:
    assert correct_speed_symbol("5", frozenset("VH")) is None
    assert correct_speed_symbol("?", SPEED) is None


@given(st.text(max_size=20))
def test_correct_digits_never_raises_and_returns_digits(text: str) -> None:
    result = correct_digits(text, field="x")
    assert result is None or (result.value.isdigit() and len(result.value) == len(text))
