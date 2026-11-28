"""Golden/failure oracle for the L1 parser (plan 5a). Skipped until ``rodi.tyre.parse_tyre_code`` exists."""

from __future__ import annotations

import importlib.util
import sys
from datetime import date
from pathlib import Path
from typing import Any

import pytest

try:
    from rodi.tyre import parse_tyre_code
except ImportError:
    pytest.skip("rodi.tyre.parse_tyre_code not implemented yet", allow_module_level=True)

from rodi.contracts import Status, TyreCodeResult

# Tests run with --import-mode=importlib, so sibling modules are loaded by path.
_spec = importlib.util.spec_from_file_location(
    "tyre_golden_cases", Path(__file__).with_name("golden_cases.py")
)
assert _spec is not None and _spec.loader is not None
_cases = importlib.util.module_from_spec(_spec)
sys.modules["tyre_golden_cases"] = _cases
_spec.loader.exec_module(_cases)

REF = date(*_cases.REFERENCE_DATE)
UNSET = _cases.UNSET
Case = _cases.Case


def run(text: str, element_id: str = "golden_001") -> TyreCodeResult:
    return parse_tyre_code(text, element_id=element_id, reference_date=REF)


def _get(obj: Any, path: str) -> Any:
    for part in path.split("."):
        if obj is None:
            return None
        obj = getattr(obj, part)
    return obj


def _enum_val(v: Any) -> Any:
    return getattr(v, "value", v)


def _assert_envelope(r: TyreCodeResult, text: str) -> None:
    assert TyreCodeResult.model_validate(r.model_dump()) == r
    assert r.level == 1
    # contracts._Model strips surrounding whitespace (str_strip_whitespace=True); inner text is verbatim
    assert r.transcription == text.strip()
    assert 0.0 <= r.confidence <= 1.0
    if r.status in (Status.UNMEASURABLE, Status.ERROR):
        assert r.reason
        assert r.needs_verification
    if r.status is Status.LOW_CONFIDENCE:
        assert r.needs_verification
    if r.status in (Status.OK, Status.LOW_CONFIDENCE):
        assert r.spec is not None


def _assert_case(c: Any) -> None:
    r = run(c.text)
    _assert_envelope(r, c.text)
    allowed = (c.status,) if isinstance(c.status, str) else c.status
    assert r.status.value in allowed, (r.status, r.reason, r.flags)
    codes = {f.code.value for f in r.flags}
    for code in c.flags:
        assert code in codes, f"missing flag {code}; got {sorted(codes)}"
    for code, fld in c.flag_fields.items():
        assert any(f.code.value == code and f.field == fld for f in r.flags), (code, fld, r.flags)
    if r.status is Status.OK:
        assert not (codes & _cases.BLOCKING_FLAGS), codes
        assert not r.needs_verification
    if r.status is Status.LOW_CONFIDENCE:
        assert r.needs_verification
    if c.spec_is_none:
        assert r.spec is None
        return
    if r.spec is None:
        assert not c.fields and c.normalized is UNSET
        return
    if c.normalized is not UNSET:
        assert r.spec.normalized == c.normalized
    for path, expected in c.fields.items():
        actual = _enum_val(_get(r.spec, path))
        if isinstance(expected, float):
            assert actual == pytest.approx(expected, abs=0.02), path
        else:
            assert actual == expected, f"{path}: {actual!r} != {expected!r}"
    if c.markings is not None:
        assert [m.value for m in r.spec.markings] == c.markings


@pytest.mark.parametrize("case", _cases.GOLDEN, ids=lambda c: c.id)
def test_golden(case: Any) -> None:
    _assert_case(case)


@pytest.mark.parametrize("case", _cases.LENIENT, ids=lambda c: c.id)
def test_lenient(case: Any) -> None:
    _assert_case(case)


@pytest.mark.parametrize("case", _cases.DOT_ONLY, ids=lambda c: c.id)
def test_dot_only_keeps_partial_spec(case: Any) -> None:
    _assert_case(case)
    r = run(case.text)
    assert r.spec is not None
    assert r.spec.dot is not None
    assert r.spec.normalized is None


@pytest.mark.parametrize("case", _cases.FAILURES, ids=lambda c: c.id)
def test_failures_are_unmeasurable_with_reason(case: Any) -> None:
    _assert_case(case)
    r = run(case.text)
    assert r.status is Status.UNMEASURABLE
    assert r.reason and r.reason.strip()
    if r.spec is not None:
        assert r.spec.width_mm is None and r.spec.rim_in is None


@pytest.mark.parametrize("text", _cases.NEVER_RAISE)
def test_hostile_inputs_never_raise(text: str) -> None:
    r = run(text)
    _assert_envelope(r, text)


def test_at_least_forty_golden_cases() -> None:
    assert len(_cases.GOLDEN) >= 40
    assert len({c.id for c in _cases.GOLDEN + _cases.FAILURES}) == len(_cases.GOLDEN) + len(_cases.FAILURES)


def test_element_id_and_meta_are_passed_through() -> None:
    r = run("205/55 R16 91V", element_id="code_007")
    assert r.element_id == "code_007"
    assert r.meta.method == "l1_parser"
    assert r.origin.value == "auto"
    assert r.meta.extra.get("reference_date") == "2026-06-01"


def test_dot_records_reference_date_and_is_deterministic() -> None:
    a = run("205/55 R16 91V DOT 4B2X 3423")
    b = run("205/55 R16 91V DOT 4B2X 3423")
    assert a.model_dump() == b.model_dump()
    assert a.spec is not None and a.spec.dot is not None
    assert a.spec.dot.reference_date == REF
