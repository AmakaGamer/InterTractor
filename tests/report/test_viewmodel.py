"""Report view-model: honesty rules, both languages, offline synthetic inspections."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

from rodi.contracts import (
    DotCode,
    Flag,
    FlagCode,
    Inspection,
    Meta,
    Origin,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    TyreSpec,
    Vehicle,
    WearPattern,
    ZoneDepth,
)
from rodi.report.strings import Lang
from rodi.report.viewmodel import ReportBranding, State, build_report_view

_ZONES = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)
LANGS = (Lang.ES, Lang.CA)
P = TyrePosition


def _tread(
    depth: float | tuple[float, float, float],
    *,
    unc: float = 0.1,
    origin: Origin = Origin.AUTO,
    flags: list[Flag] | None = None,
    confidence: float = 0.9,
    zones: int = 3,
) -> TreadResult:
    depths = (depth, depth, depth) if isinstance(depth, float | int) else depth
    zs = [
        ZoneDepth(zone=z, depth_mm=d, uncertainty_mm=unc, confidence=0.9, status=Status.OK)
        for z, d in zip(_ZONES, depths, strict=True)
    ][:zones]
    partial = zones < 3
    if partial:
        zs.append(ZoneDepth(zone=_ZONES[zones], confidence=0.0, status=Status.UNMEASURABLE))
    needs = partial or any(z.near_threshold for z in zs) or confidence < 0.5
    return TreadResult(
        element_id="t",
        status=Status.UNMEASURABLE if partial else Status.LOW_CONFIDENCE if needs else Status.OK,
        reason="one zone missing" if partial else None,
        confidence=confidence,
        needs_verification=needs,
        zones=zs,
        origin=origin,
        flags=flags or [],
        meta=Meta(method="test"),
    )


def _unmeasurable() -> TreadResult:
    return TreadResult.failed(element_id="t", status=Status.UNMEASURABLE, reason="blurry", method="test")


def _side(spec: TyreSpec) -> TyreCodeResult:
    return TyreCodeResult(
        element_id="s", level=2, status=Status.OK, confidence=0.9, spec=spec, meta=Meta(method="test")
    )


def _insp(
    treads: dict[TyrePosition, TreadResult | None],
    sidewalls: dict[TyrePosition, TyreCodeResult] | None = None,
    plate: str | None = None,
) -> Inspection:
    sidewalls = sidewalls or {}
    positions = set(treads) | set(sidewalls)
    return Inspection(
        inspection_id="i1",
        created_at=datetime(2026, 11, 28, tzinfo=UTC),
        vehicle=Vehicle(plate=plate),
        tyres=[
            TyreInspection(position=p, tread=treads.get(p), sidewall=sidewalls.get(p))
            for p in sorted(positions, key=lambda x: x.value)
        ],
    )


def _all(fl: float, fr: float, rl: float, rr: float) -> Inspection:
    return _insp({P.FL: _tread(fl), P.FR: _tread(fr), P.RL: _tread(rl), P.RR: _tread(rr)})


def _axle(view_axles: list, name: str):  # type: ignore[no-untyped-def]
    return next(a for a in view_axles if a.axle.value == name)


def _row(view, pos: TyrePosition):  # type: ignore[no-untyped-def]
    return next(r for r in view.tyres if r.position is pos)


def test_all_ok_both_languages() -> None:
    for lang, word in ((Lang.ES, "Correcto"), (Lang.CA, "Correcte")):
        view = build_report_view(_all(6.0, 5.5, 5.0, 6.5), lang)
        assert [a.state for a in view.axles] == [State.OK, State.OK]
        assert all(a.headline.endswith(word) for a in view.axles)
        assert not view.is_mock and view.mock_banner is None
        assert not any(a.needs_verification for a in view.axles)


def test_example_rear_axle_change_golden() -> None:
    insp = _all(4.8, 4.5, 2.7, 2.9)
    es = build_report_view(insp, "es")
    ca = build_report_view(insp, "ca")
    assert _axle(es.axles, "rear").headline == "Eje trasero: Cambiar"
    assert _axle(ca.axles, "rear").headline == "Eix posterior: Canviar"
    assert _axle(es.axles, "front").headline == "Eje delantero: Correcto"
    assert _axle(es.axles, "rear").positions == [P.RL, P.RR]
    assert "Cambie las dos ruedas del eje" in _axle(es.axles, "rear").sentences
    assert "Canvieu les dues rodes de l'eix" in _axle(ca.axles, "rear").sentences
    assert _row(es, P.RL).depth_text == "2,7 mm"


def test_illegal_axle_both_languages() -> None:
    insp = _all(6.0, 5.5, 1.2, 5.0)
    assert _axle(build_report_view(insp, "es").axles, "rear").headline == "Eje trasero: Ilegal"
    ca = build_report_view(insp, "ca")
    assert _axle(ca.axles, "rear").headline == "Eix posterior: Il·legal"
    assert any("mínim legal" in s for s in _axle(ca.axles, "rear").sentences)


def test_mixed_axles() -> None:
    view = build_report_view(_all(3.5, 6.0, 2.7, 2.9), "es")
    assert _axle(view.axles, "front").state is State.PLAN
    assert _axle(view.axles, "rear").state is State.CHANGE


@pytest.mark.parametrize("lang", LANGS)
def test_missing_tyre_row_and_axle_verify(lang: Lang) -> None:
    insp = _insp({P.FL: _tread(5.0), P.RL: _tread(5.0), P.RR: _tread(5.0)})
    view = build_report_view(insp, lang)
    row = _row(view, P.FR)
    assert row.depth_text is None and row.state is State.UNMEASURED
    assert row.unmeasured_text in ("Rueda no revisada", "Roda no revisada")
    assert _axle(view.axles, "front").needs_verification


@pytest.mark.parametrize(
    ("lang", "text"), [(Lang.ES, "No se ha podido medir"), (Lang.CA, "No s'ha pogut mesurar")]
)
def test_axle_with_nothing_measured_is_never_correct(lang: Lang, text: str) -> None:
    insp = _insp({P.FL: _unmeasurable(), P.RL: _tread(5.0), P.RR: _tread(5.0)})  # FR missing, FL unmeasurable
    axle = _axle(build_report_view(insp, lang).axles, "front")
    assert axle.state is State.UNMEASURED
    assert axle.positions == []
    assert axle.needs_verification
    assert any(text in s for s in axle.sentences)
    assert not any(w in axle.headline for w in ("Correcto", "Correcte"))
    assert any("verificar" in s for s in axle.sentences)


@pytest.mark.parametrize("lang", LANGS)
def test_unmeasurable_tread_has_no_number(lang: Lang) -> None:
    view = build_report_view(_insp({P.FL: _unmeasurable(), P.FR: _tread(5.0)}), lang)
    row = _row(view, P.FL)
    assert row.depth_text is None and row.reliability_label is None
    assert row.unmeasured_text and "mm" not in row.unmeasured_text
    assert row.needs_verification


def test_partial_zones_show_min_with_verify_label() -> None:
    insp = _insp({P.FL: _tread((4.5, 3.8, 4.9), zones=2), P.FR: _tread(5.0)})
    row = _row(build_report_view(insp, "es"), P.FL)
    assert row.depth_text == "3,8 mm"
    assert row.reliability_label == "Por verificar"
    assert row.needs_verification
    assert _row(build_report_view(insp, "ca"), P.FL).reliability_label == "Per verificar"


@pytest.mark.parametrize(
    ("kwargs", "es", "ca"),
    [
        ({"confidence": 0.85}, "Medido", "Mesurat"),
        ({"confidence": 0.8}, "Medido", "Mesurat"),
        ({"confidence": 0.6}, "Estimado", "Estimat"),
        ({"confidence": 0.5}, "Estimado", "Estimat"),
        ({"confidence": 0.3}, "Por verificar", "Per verificar"),
        ({"origin": Origin.MANUAL}, "Introducido a mano", "Introduït a mà"),
    ],
)
def test_confidence_words(kwargs: dict, es: str, ca: str) -> None:  # type: ignore[type-arg]
    insp = _insp({P.FL: _tread(5.0, **kwargs)})
    assert _row(build_report_view(insp, "es"), P.FL).reliability_label == es
    assert _row(build_report_view(insp, "ca"), P.FL).reliability_label == ca


def test_needs_verification_overrides_high_confidence() -> None:
    insp = _insp({P.FL: _tread(3.05, unc=0.3, confidence=0.95)})  # straddles the 3.0 threshold
    row = _row(build_report_view(insp, "es"), P.FL)
    assert row.reliability_label == "Por verificar" and row.needs_verification


def test_manual_near_threshold_keeps_manual_label_but_flags_verify() -> None:
    insp = _insp({P.RL: _tread(3.0, unc=0.5, origin=Origin.MANUAL), P.RR: _tread(5.0)})
    view = build_report_view(insp, "es")
    row = _row(view, P.RL)
    assert row.reliability_label == "Introducido a mano" and row.needs_verification
    assert _axle(view.axles, "rear").needs_verification


@pytest.mark.parametrize(("lang", "banner"), [(Lang.ES, "DATOS DE PRUEBA"), (Lang.CA, "DADES DE PROVA")])
def test_mock_banner_by_origin_and_by_flag(lang: Lang, banner: str) -> None:
    by_origin = build_report_view(_insp({P.FL: _tread(5.0, origin=Origin.MOCK)}), lang)
    by_flag = build_report_view(_insp({P.FL: _tread(5.0, flags=[Flag(code=FlagCode.MOCK_DATA)])}), lang)
    for view in (by_origin, by_flag):
        assert view.is_mock
        assert view.mock_banner and banner in view.mock_banner


@pytest.mark.parametrize("lang", LANGS)
def test_old_tyre_advice_is_not_a_legal_obligation(lang: Lang) -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V", dot=DotCode(raw="d", age_years=7.4))
    insp = _insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)})
    view = build_report_view(insp, lang)
    assert _row(view, P.FL).age_text in ("7 años", "7 anys")
    assert len(view.notes) == 1
    assert ("no es una obligación legal" in view.notes[0]) or ("no és una obligació legal" in view.notes[0])


def test_young_tyre_has_no_age_note() -> None:
    spec = TyreSpec(raw="x", dot=DotCode(raw="d", age_years=2.9))
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), "es")
    assert view.notes == [] and _row(view, P.FL).age_text == "2 años"


@pytest.mark.parametrize(("lang", "text"), [(Lang.ES, "Edad no disponible"), (Lang.CA, "Edat no disponible")])
def test_unknown_dot_age(lang: Lang, text: str) -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V")
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), lang)
    assert _row(view, P.FL).age_text == text
    assert _row(view, P.FR).age_text == text  # no tyre at all


def test_size_in_plain_words_from_known_fields_only() -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16 91V", load_index=91, speed_symbol="H")
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), "es")
    assert _row(view, P.FL).size_text == "205/55 R16 91V · carga máx. 615 kg · hasta 210 km/h"
    ca = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), "ca")
    assert _row(ca, P.FL).size_text == "205/55 R16 91V · càrrega màx. 615 kg · fins a 210 km/h"


def test_size_without_load_or_speed_and_unread() -> None:
    spec = TyreSpec(raw="x", normalized="205/55 R16")
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), "es")
    assert _row(view, P.FL).size_text == "205/55 R16"
    assert _row(view, P.FR).size_text == "No leído"
    assert _row(build_report_view(_insp({P.FL: _tread(5.0)}), "ca"), P.FL).size_text == "No llegit"


def test_zr_speed_is_phrased_as_minimum() -> None:
    spec = TyreSpec(raw="x", normalized="225/45 ZR17", speed_kmh=240, speed_is_minimum=True)
    view = build_report_view(_insp({P.FL: _tread(5.0)}, {P.FL: _side(spec)}), "es")
    assert "más de 240 km/h" in _row(view, P.FL).size_text


def test_uneven_wear_note_is_a_possibility() -> None:
    tread = _tread((2.5, 6.0, 6.0))
    assert tread.wear is WearPattern.INNER_EDGE
    view = build_report_view(_insp({P.FL: tread, P.FR: _tread(6.0)}), "es")
    assert len(view.notes) == 1 and "puede indicar" in view.notes[0]


def test_plate_header_only_and_not_logged(caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("DEBUG")
    view = build_report_view(_insp({P.FL: _tread(5.0)}, plate="1234ABC"), "es")
    assert view.plate == "1234ABC"
    assert "1234ABC" not in caplog.text
    body = json.dumps({k: v for k, v in view.model_dump(mode="json").items() if k != "plate"})
    assert "1234ABC" not in body
    assert build_report_view(_insp({P.FL: _tread(5.0)}), "es").plate is None


def test_branding_defaults_and_overrides(tmp_path: Path) -> None:
    insp = _all(5.0, 5.0, 5.0, 5.0)
    assert build_report_view(insp, "es").workshop_name == "Tu taller"
    assert build_report_view(insp, "ca").workshop_name == "El teu taller"
    brand = ReportBranding("Taller Pepe", tmp_path / "logo.png", "Gracias")
    view = build_report_view(insp, "es", brand)
    assert view.workshop_name == "Taller Pepe" and view.footer == "Gracias"
    assert "logo" not in view.model_dump_json()
    assert view.date_text == "28/11/2026"


def test_empty_inspection_does_not_crash_and_claims_nothing() -> None:
    view = build_report_view(_insp({}), "es")
    assert [a.state for a in view.axles] == [State.UNMEASURED, State.UNMEASURED]
    assert all(r.depth_text is None for r in view.tyres)
    assert len(view.tyres) == 4


def test_no_float_repr_in_customer_text() -> None:
    view = build_report_view(_all(4.8, 4.5, 2.7, 2.9), "es")
    text = json.dumps(view.model_dump(mode="json"), ensure_ascii=False)
    assert not re.search(r"\d\.\d", text)  # decimal comma only
    assert not re.search(r"\{\w*\}", text)


def test_unsupported_language_rejected() -> None:
    with pytest.raises(ValueError, match="Unsupported"):
        build_report_view(_all(5.0, 5.0, 5.0, 5.0), "fr")


def test_legend_and_footer_localised() -> None:
    view = build_report_view(_all(5.0, 5.0, 5.0, 5.0), "ca")
    assert len(view.legend) == 5 and "Il·legal" in view.legend[3]
    assert view.footer.startswith("Informe orientatiu")
