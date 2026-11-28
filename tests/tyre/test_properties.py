"""Property-based and adversarial tests for the L1 parser (never raises, round trip, determinism, DOT mixing)."""

from __future__ import annotations

from datetime import date

import pytest
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from rodi.contracts import FlagCode, Status, TyreCodeResult
from rodi.tyre import load_kg, parse_tyre_code, render_normalized, speed_kmh
from rodi.tyre.tables import SPEED_KMH

REF = date(2026, 6, 1)
PROFILE = settings(
    max_examples=150,
    deadline=200,
    derandomize=True,
    suppress_health_check=[HealthCheck.too_slow],
)
_SINGLE_SYMBOLS = sorted(s for s in SPEED_KMH if len(s) == 1)
_ZR_SYMBOLS = ["V", "W", "Y"]
_BLOCKING = {
    FlagCode.OCR_CORRECTION,
    FlagCode.PARSE_AMBIGUOUS,
    FlagCode.DOT_AMBIGUOUS,
    FlagCode.OUT_OF_RANGE,
    FlagCode.FIELD_MISSING,
}
_TYRE_ALPHABET = "0123456789/RZC LTP()-.+DOTXLM"


def parse(text: str) -> TyreCodeResult:
    return parse_tyre_code(text, element_id="p", reference_date=REF)


@st.composite
def valid_codes(draw: st.DrawFn) -> dict[str, object]:
    zr = draw(st.booleans())
    commercial = draw(st.booleans())
    prefix = "" if commercial else draw(st.sampled_from(["", "LT"]))
    load = draw(st.integers(60, 130))
    dual = draw(st.one_of(st.none(), st.integers(60, load)))
    symbol = draw(st.sampled_from(_ZR_SYMBOLS if zr else _SINGLE_SYMBOLS))
    return {
        "prefix": prefix,
        "width": draw(st.integers(27, 71)) * 5,
        "aspect": draw(st.integers(5, 17)) * 5,
        "rim": draw(st.integers(13, 22)),
        "zr": zr,
        "commercial": commercial,
        "load": load,
        "dual": dual,
        "symbol": symbol,
        "xl": draw(st.booleans()),
    }


def build_text(c: dict[str, object]) -> str:
    load = f"{c['load']}/{c['dual']}" if c["dual"] is not None else str(c["load"])
    size = f"{c['prefix']}{c['width']}/{c['aspect']} {'ZR' if c['zr'] else 'R'}{c['rim']}"
    size += "C" if c["commercial"] else ""
    text = f"{size} {load}{c['symbol']}"
    return text + (" XL" if c["xl"] else "")


@PROFILE
@given(st.text(max_size=700))
def test_arbitrary_text_never_raises_and_validates(text: str) -> None:
    result = parse(text)
    TyreCodeResult.model_validate(result.model_dump())
    assert result.status is not Status.ERROR
    assert result.transcription is not None
    assert result.transcription.strip() == text.strip()  # contract strips surrounding whitespace


@PROFILE
@given(st.text(alphabet=_TYRE_ALPHABET, max_size=80))
def test_tyre_like_alphabet_invariants(text: str) -> None:
    result = parse(text)
    TyreCodeResult.model_validate(result.model_dump())
    assert result.status is not Status.ERROR
    assert 0.0 <= result.confidence <= 1.0
    if result.status in (Status.OK, Status.LOW_CONFIDENCE):
        assert result.spec is not None
    if result.status is Status.UNMEASURABLE:
        assert result.reason
    if result.status is Status.OK:
        assert result.spec is not None and result.spec.normalized is not None
        assert not result.needs_verification
        assert not {f.code for f in result.flags} & _BLOCKING
    spec = result.spec
    if spec is not None:
        if spec.load_index is not None:
            assert spec.load_kg == load_kg(spec.load_index)
        if spec.speed_symbol is not None and not spec.speed_is_minimum:
            assert spec.speed_kmh == speed_kmh(spec.speed_symbol)
        if spec.speed_symbol is None and not spec.zr:
            assert spec.speed_kmh is None


@PROFILE
@given(st.text(alphabet=_TYRE_ALPHABET, max_size=80))
def test_same_input_same_json(text: str) -> None:
    assert parse(text).model_dump_json() == parse(text).model_dump_json()


@PROFILE
@given(st.text(alphabet=st.characters(blacklist_categories=("Cs",)), min_size=500, max_size=1500))
def test_very_long_unicode_is_handled(text: str) -> None:
    result = parse(text)
    TyreCodeResult.model_validate(result.model_dump())
    if len(text) > 512:
        assert result.status is Status.UNMEASURABLE


@PROFILE
@given(valid_codes())
def test_valid_code_round_trips(code: dict[str, object]) -> None:
    text = build_text(code)
    first = parse(text)
    assert first.status is Status.OK, (text, first.reason, first.flags)
    spec = first.spec
    assert spec is not None and spec.normalized is not None
    assert (spec.width_mm, spec.aspect_ratio, spec.rim_in) == (code["width"], code["aspect"], code["rim"])
    assert (spec.load_index, spec.load_index_dual, spec.speed_symbol) == (
        code["load"],
        code["dual"],
        code["symbol"],
    )
    assert spec.zr is code["zr"]
    assert spec.load_kg == load_kg(int(code["load"]))  # type: ignore[call-overload]
    second = parse(spec.normalized)
    assert second.spec is not None
    assert second.spec.normalized == spec.normalized
    assert render_normalized(second.spec) == spec.normalized
    for field in (
        "width_mm",
        "aspect_ratio",
        "rim_in",
        "load_index",
        "load_index_dual",
        "speed_symbol",
        "zr",
    ):
        assert getattr(second.spec, field) == getattr(spec, field)


@PROFILE
@given(valid_codes(), st.sampled_from(["lower", "upper", "spaced", "nbsp"]))
def test_case_and_whitespace_variants_keep_fields(code: dict[str, object], variant: str) -> None:
    text = build_text(code)
    if variant == "lower":
        text = text.lower()
    elif variant == "upper":
        text = text.upper()
    elif variant == "spaced":
        text = "   " + text.replace(" ", "   ") + "  "
    else:
        text = text.replace(" ", "\u00a0")
    spec = parse(text).spec
    assert spec is not None
    assert (spec.width_mm, spec.aspect_ratio, spec.rim_in) == (code["width"], code["aspect"], code["rim"])
    assert spec.load_index == code["load"]


# --- DOT mixed with size (suspected grammar/non-metric interaction) -----------------------------------------

SIZE = "205/55 R16 91V"
DOTS = [
    "DOT 4B2X 3423",
    "DOT 2X34 3423",
    "DOT 4B 2X 3423",
    "DOT 2X 3423",
    "DOT 1X 3423",
    "D.O.T. 4B2X 3423",
    "DOT: 4B2X 3423",
    "DOT4B2X3423",
]


@pytest.mark.parametrize("dot", DOTS)
@pytest.mark.parametrize("order", ["dot_first", "size_first", "sandwich"])
def test_size_and_dot_in_any_order_keep_both(dot: str, order: str) -> None:
    text = {
        "dot_first": f"{dot} {SIZE}",
        "size_first": f"{SIZE} {dot}",
        "sandwich": f"205/55 R16 {dot} 91V",
    }[order]
    result = parse(text)
    spec = result.spec
    assert spec is not None, text
    assert spec.normalized == "205/55 R16 91V" or order == "sandwich", text
    assert (spec.width_mm, spec.aspect_ratio, spec.rim_in) == (205, 55, 16.0), text
    assert spec.dot is not None, text
    assert (spec.dot.week, spec.dot.year) == (34, 2023), text
    assert result.status is not Status.UNMEASURABLE


@pytest.mark.parametrize("dot", ["DOT 2X 3423", "DOT 3X 3423", "DOT 2X34 3423", "DOT 12 3423"])
def test_nonmetric_looking_dot_body_is_not_read_as_nonmetric_size(dot: str) -> None:
    result = parse(dot)
    assert result.spec is not None and result.spec.dot is not None
    assert result.spec.dot.week == 34
    assert result.reason is None or "non-metric" not in result.reason


@pytest.mark.parametrize("dot", ["DOT 2X 3423", "DOT 2X34 3423", "DOT 4B2X 3423"])
def test_dot_only_never_invents_a_size(dot: str) -> None:
    result = parse(dot)
    assert result.status is Status.LOW_CONFIDENCE
    assert result.spec is not None
    assert result.spec.width_mm is None and result.spec.rim_in is None
    assert any(f.code is FlagCode.FIELD_MISSING and f.field == "size" for f in result.flags)


def test_real_nonmetric_size_beside_dot_is_unmeasurable_size_but_keeps_dot() -> None:
    result = parse("7.00-16 DOT 4B2X 3423")
    assert result.spec is None or result.spec.width_mm is None
    assert result.spec is not None and result.spec.dot is not None and result.spec.dot.week == 34


@pytest.mark.parametrize(
    "text",
    [
        "205/55 R16 91V DOT",
        "DOT 205/55 R16 91V",
        "DOT 4B2X 99 205/55R16 91V",
        "DOT 4B2X 205/55R16 91V",
    ],
)
def test_dot_keyword_without_valid_date_does_not_hide_size(text: str) -> None:
    spec = parse(text).spec
    assert spec is not None
    assert (spec.width_mm, spec.aspect_ratio, spec.rim_in) == (205, 55, 16.0), text


@pytest.mark.parametrize("text", ["", " ", "\x00", "DOT", "R16", "91V", "205/55", "3423", "‮205/55R16"])
def test_degenerate_inputs_never_error(text: str) -> None:
    result = parse(text)
    TyreCodeResult.model_validate(result.model_dump())
    assert result.status is not Status.ERROR


@pytest.mark.parametrize("text", ["\ud800", "205/55 R16 91V \udcff"])
def test_lone_surrogate_never_raises(text: str) -> None:
    result = parse(text)
    assert result.status in (Status.ERROR, Status.UNMEASURABLE, Status.LOW_CONFIDENCE, Status.OK)
