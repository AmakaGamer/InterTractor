"""Review fixes for the L4 report: partial axles, doubtful sidewalls, hedged illegal, dates, PDF fit (es + ca)."""

from __future__ import annotations

import io
from datetime import UTC, datetime
from typing import Any

import pdfplumber
import pytest

from rodi.contracts import (
    AxleAction,
    DotCode,
    Inspection,
    Meta,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    TyreSpec,
    Vehicle,
    ZoneDepth,
)
from rodi.report.pdf import render_pdf
from rodi.report.strings import Lang
from rodi.report.viewmodel import (
    State,
    _fallback_madrid_tz,
    build_report_view,
    local_date_text,
)

P = TyrePosition
LANGS = (Lang.ES, Lang.CA)
_ZONES = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)
_MISSING_FR = {
    Lang.ES: "Falta medir la rueda delantera derecha: revísela en el taller",
    Lang.CA: "Falta mesurar la roda davantera dreta: reviseu-la al taller",
}
_CORRECT_WORDS = ("Correcto", "Correcte")


def _tread(depth_mm: float, unc_mm: float = 0.05) -> TreadResult:
    zones = [
        ZoneDepth(zone=z, depth_mm=depth_mm, uncertainty_mm=unc_mm, confidence=0.9, status=Status.OK)
        for z in _ZONES
    ]
    near = any(z.near_threshold for z in zones)
    return TreadResult(
        element_id="t",
        status=Status.LOW_CONFIDENCE if near else Status.OK,
        confidence=0.9,
        needs_verification=near,
        zones=zones,
        meta=Meta(method="test"),
    )


def _unmeasurable() -> TreadResult:
    return TreadResult.failed(element_id="t", status=Status.UNMEASURABLE, reason="blurry", method="test")


def _side(spec: TyreSpec, status: Status = Status.OK, confidence: float = 0.9, **kw: Any) -> TyreCodeResult:
    return TyreCodeResult(
        element_id="s",
        level=2,
        status=status,
        confidence=confidence,
        spec=spec,
        reason=None if status in (Status.OK, Status.LOW_CONFIDENCE) else "blurry",
        meta=Meta(method="test"),
        **kw,
    )


def _insp(
    treads: dict[TyrePosition, TreadResult], sidewalls: dict[TyrePosition, TyreCodeResult] | None = None
) -> Inspection:
    sidewalls = sidewalls or {}
    return Inspection(
        inspection_id="i1",
        created_at=datetime(2026, 11, 28, 12, tzinfo=UTC),
        vehicle=Vehicle(plate=None),
        tyres=[
            TyreInspection(position=p, tread=treads.get(p), sidewall=sidewalls.get(p))
            for p in sorted(set(treads) | set(sidewalls), key=lambda x: x.value)
        ],
    )


def _axle(view: Any, name: str) -> Any:
    return next(a for a in view.axles if a.axle.value == name)


def _row(view: Any, pos: TyrePosition) -> Any:
    return next(r for r in view.tyres if r.position is pos)


# --- 1. partially measured axle -------------------------------------------------------------------------------


@pytest.mark.parametrize("lang", LANGS)
@pytest.mark.parametrize("missing", ["absent", "unmeasurable"])
def test_axle_with_one_tyre_unmeasured_and_other_fine_is_never_correct(lang: Lang, missing: str) -> None:
    treads = {P.FL: _tread(6.0), P.RL: _tread(6.0), P.RR: _tread(6.0)}
    if missing == "unmeasurable":
        treads[P.FR] = _unmeasurable()
    view = build_report_view(_insp(treads), lang)
    front = _axle(view, "front")
    assert front.state is State.UNMEASURED
    assert not any(w in " ".join([front.headline, *front.sentences]) for w in _CORRECT_WORDS)
    assert "Todo correcto" not in " ".join(front.sentences) and "Tot correcte" not in " ".join(
        front.sentences
    )
    assert _MISSING_FR[lang] in front.sentences
    assert front.needs_verification
    assert _axle(view, "rear").state is State.OK


@pytest.mark.parametrize("lang", LANGS)
def test_axle_with_missing_tyre_keeps_the_action_of_the_measured_tyre(lang: Lang) -> None:
    view = build_report_view(_insp({P.FL: _tread(2.5), P.RL: _tread(6.0), P.RR: _tread(6.0)}), lang)
    front = _axle(view, "front")
    assert front.state is State.CHANGE
    assert front.headline.endswith("Cambiar" if lang is Lang.ES else "Canviar")
    assert _MISSING_FR[lang] in front.sentences
    assert len(front.sentences) >= 3  # action, pair note, missing tyre, verify


# --- 4. hedged illegal ----------------------------------------------------------------------------------------

_HEDGED = {
    Lang.ES: "Puede estar por debajo del mínimo legal: no circule hasta comprobarlo en el taller",
    Lang.CA: "Pot estar per sota del mínim legal: no circuleu fins a comprovar-ho al taller",
}
_PLAIN = {
    Lang.ES: "Cambio inmediato: por debajo del mínimo legal",
    Lang.CA: "Canvi immediat: per sota del mínim legal",
}


@pytest.mark.parametrize("lang", LANGS)
def test_doubtful_illegal_reading_is_hedged_but_keeps_urgency(lang: Lang) -> None:
    base = {P.FL: _tread(6.0), P.FR: _tread(6.0), P.RR: _tread(6.0)}
    doubtful = build_report_view(_insp({**base, P.RL: _tread(1.5, unc_mm=0.3)}), lang)
    solid = build_report_view(_insp({**base, P.RL: _tread(1.0)}), lang)
    d, s = _axle(doubtful, "rear"), _axle(solid, "rear")
    assert d.state is State.ILLEGAL and s.state is State.ILLEGAL
    assert _HEDGED[lang] in d.sentences and _PLAIN[lang] not in d.sentences
    assert _PLAIN[lang] in s.sentences and _HEDGED[lang] not in s.sentences


@pytest.mark.parametrize("lang", LANGS)
def test_solid_illegal_with_only_a_missing_tyre_is_not_hedged(lang: Lang) -> None:
    view = build_report_view(_insp({P.RL: _tread(1.0), P.FL: _tread(6.0), P.FR: _tread(6.0)}), lang)
    rear = _axle(view, "rear")
    assert rear.state is State.ILLEGAL and rear.needs_verification
    assert _PLAIN[lang] in rear.sentences and _HEDGED[lang] not in rear.sentences


# --- 2/7. sidewall reliability and old-tyre wording -----------------------------------------------------------


@pytest.mark.parametrize(
    "kw",
    [
        {"status": Status.LOW_CONFIDENCE, "confidence": 0.6, "needs_verification": True},
        {"needs_verification": True},
        {"confidence": 0.3},
    ],
)
@pytest.mark.parametrize(("lang", "suffix"), [(Lang.ES, "(por verificar)"), (Lang.CA, "(per verificar)")])
def test_doubtful_sidewall_marks_size_and_age_and_hedges_the_old_note(
    lang: Lang, suffix: str, kw: dict[str, Any]
) -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V", dot=DotCode(raw="d", age_years=7.4))
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec, **kw)}), lang)
    row = _row(view, P.FL)
    assert row.size_text.endswith(suffix) and row.age_text.endswith(suffix)
    assert row.age_text.startswith("7 ")
    assert view.notes[0].split(": ", 1)[1].startswith(("Posiblemente", "Possiblement"))
    assert suffix in view.notes[0]


@pytest.mark.parametrize("lang", LANGS)
def test_confident_sidewall_has_no_verify_marker(lang: Lang) -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V", dot=DotCode(raw="d", age_years=7.4))
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), lang)
    row = _row(view, P.FL)
    assert "verificar" not in row.size_text + row.age_text
    assert "Posiblemente" not in view.notes[0] and "Possiblement" not in view.notes[0]


@pytest.mark.parametrize(("lang", "unread"), [(Lang.ES, "No leído"), (Lang.CA, "No llegit")])
@pytest.mark.parametrize("status", [Status.UNMEASURABLE, Status.ERROR])
def test_unusable_sidewall_reads_as_not_read_and_gives_no_age_advice(
    lang: Lang, unread: str, status: Status
) -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V", dot=DotCode(raw="d", age_years=9.0))
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec, status, 0.0)}), lang)
    row = _row(view, P.FL)
    assert row.size_text == unread
    assert row.age_text in ("Edad no disponible", "Edat no disponible")
    assert view.notes == []


@pytest.mark.parametrize(("lang", "old"), [(Lang.ES, "de 6 años o más"), (Lang.CA, "de 6 anys o més")])
def test_old_tyre_wording_matches_the_threshold(lang: Lang, old: str) -> None:
    at_threshold = TyreSpec(raw="x", dot=DotCode(raw="d", age_years=6.0))
    note = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(at_threshold)}), lang).notes[0]
    assert old in note
    young = TyreSpec(raw="x", dot=DotCode(raw="d", age_years=5.9))
    assert build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(young)}), lang).notes == []


# --- 5. spare ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(("lang", "label"), [(Lang.ES, "Rueda de repuesto"), (Lang.CA, "Roda de recanvi")])
def test_spare_has_localised_label_and_no_raw_code(lang: Lang, label: str) -> None:
    view = build_report_view(_insp({P.FL: _tread(5.0), P.SPARE: _tread(1.0)}), lang)
    assert _row(view, P.SPARE).position_label == label
    texts = [x for r in view.tyres for x in (r.position_label, r.size_text, r.age_text, r.state_label)]
    assert all("SPARE" not in x for x in [*texts, *view.notes])
    assert all("SPARE" not in n for n in view.notes)


# --- 6. dates ------------------------------------------------------------------------------------------------


def test_dates_are_formatted_in_madrid_time() -> None:
    assert local_date_text(datetime(2026, 11, 28, 23, 30, tzinfo=UTC)) == "29/11/2026"  # CET
    assert local_date_text(datetime(2026, 7, 1, 22, 30, tzinfo=UTC)) == "02/07/2026"  # CEST
    assert local_date_text(datetime(2026, 11, 28, 12, 0, tzinfo=UTC)) == "28/11/2026"
    assert local_date_text(datetime(2026, 11, 28, 23, 30)) == "29/11/2026"  # naive = UTC
    late = _insp({P.FL: _tread(5.0)}).model_copy(
        update={"created_at": datetime(2026, 11, 28, 23, 30, tzinfo=UTC)}
    )
    assert build_report_view(late, "es").date_text == "29/11/2026"


@pytest.mark.parametrize(
    ("moment", "expected"),
    [
        (datetime(2026, 3, 29, 0, 59, tzinfo=UTC), "CET"),  # last Sunday of March, switch at 01:00 UTC
        (datetime(2026, 3, 29, 1, 0, tzinfo=UTC), "CEST"),
        (datetime(2026, 10, 25, 0, 59, tzinfo=UTC), "CEST"),  # last Sunday of October
        (datetime(2026, 10, 25, 1, 0, tzinfo=UTC), "CET"),
    ],
)
def test_fallback_madrid_rule_follows_the_eu_switch_dates(moment: datetime, expected: str) -> None:
    assert _fallback_madrid_tz(moment).tzname(None) == expected


# --- 3. PDF fit ---------------------------------------------------------------------------------------------

_ACTION_DEPTH_MM = {
    AxleAction.NONE: 6.0,
    AxleAction.PLAN: 3.5,
    AxleAction.REPLACE: 2.5,
    AxleAction.REPLACE_NOW: 1.0,
}


@pytest.mark.parametrize("missing", [False, True], ids=["all-tyres", "missing-tyre"])
@pytest.mark.parametrize("verify", [False, True], ids=["solid", "verify"])
@pytest.mark.parametrize("action", list(AxleAction), ids=lambda a: a.value)
@pytest.mark.parametrize("lang", LANGS)
def test_axle_text_is_never_truncated_and_pdf_stays_one_page(
    lang: Lang, action: AxleAction, verify: bool, missing: bool
) -> None:
    depth_mm = _ACTION_DEPTH_MM[action]
    rear = {P.RL: _tread(depth_mm, 0.3 if verify else 0.05), P.RR: _tread(depth_mm)}
    front = {P.FL: _tread(depth_mm, 0.3 if verify else 0.05)}
    if not missing:
        front[P.FR] = _tread(depth_mm)
    view = build_report_view(_insp({**front, **rear}), lang)
    if missing:
        assert any("Falta" in s for a in view.axles for s in a.sentences)
    pdf = render_pdf(view)
    with pdfplumber.open(io.BytesIO(pdf)) as doc:
        assert len(doc.pages) == 1
        text = doc.pages[0].extract_text() or ""
    assert "…" not in text
    for axle in view.axles:
        assert axle.sentences[-1].rstrip(".").split()[-1] in text  # the last word of the axle text is printed
