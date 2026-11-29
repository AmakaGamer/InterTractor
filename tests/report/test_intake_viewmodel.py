"""Intake-sheet view-model: honesty rules, numbering, pins, fingerprint; synthetic walk-arounds only."""

from __future__ import annotations

import re
from datetime import UTC, datetime

import pytest

from rodi.contracts import (
    BBox,
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    DiagramPoint,
    Evidence,
    Flag,
    FlagCode,
    Inspection,
    Meta,
    Origin,
    ReviewDecision,
    Severity,
    Side,
    Status,
    TimeRange,
    Vehicle,
    WalkaroundResult,
)
from rodi.report.intake_viewmodel import (
    ConformityInfo,
    IntakeView,
    NoWalkaround,
    RowStatus,
    SigState,
    WalkaroundUnusable,
    build_intake_view,
    effective_status,
    sheet_fingerprint,
    spread_pins,
)
from rodi.report.viewmodel import ReportBranding

NOW = datetime(2026, 11, 29, 13, 35, tzinfo=UTC)
PENDING = DamageStatus.PENDING_VERIFICATION


def _item(number: int, **kw: object) -> DamageItem:
    base: dict[str, object] = {
        "damage_id": f"d{number:02d}",
        "number": number,
        "zone": CarZone(part=CarPart.REAR_DOOR, side=Side.RIGHT),
        "damage_type": DamageType.DENT,
        "description_es": "Abolladura en la puerta.",
        "confidence": 0.9,
        "status": DamageStatus.CONFIRMED,
    }
    base.update(kw)
    return DamageItem.model_validate(base)


def _walk(damages: list[DamageItem], status: Status = Status.OK, **kw: object) -> WalkaroundResult:
    return WalkaroundResult.model_validate(
        {
            "status": status,
            "confidence": 0.8,
            "needs_verification": status is Status.LOW_CONFIDENCE,
            "reason": None if status in (Status.OK, Status.LOW_CONFIDENCE) else "failed",
            "meta": Meta(method="test"),
            "element_id": "w1",
            "damages": damages,
            **kw,
        }
    )


def _inspection(damages: list[DamageItem], status: Status = Status.OK, **kw: object) -> Inspection:
    return Inspection(
        inspection_id="i1",
        created_at=NOW,
        vehicle=Vehicle(plate="1234ABC", make_model="Seat Ibiza", mileage_km=12000),
        walkaround=_walk(damages, status, **kw),
    )


def _view(damages: list[DamageItem], status: Status = Status.OK, **kw: object) -> IntakeView:
    return build_intake_view(_inspection(damages, status, **kw))


def test_rejected_excluded_and_counted_with_stable_numbers() -> None:
    view = _view([_item(1), _item(2), _item(3, review=ReviewDecision.REJECTED), _item(4)])
    assert [r.number for r in view.rows] == [1, 2, 4]
    assert view.discarded_line == "1 detección descartada por recepción (nº 3)."
    assert [p.number for p in view.pins] == [1, 2, 4]


def test_discarded_plural_lists_numbers_sorted() -> None:
    items = [_item(n, review=ReviewDecision.REJECTED) for n in (6, 2, 4)] + [_item(1)]
    assert _view(items).discarded_line == "3 detecciones descartadas por recepción (nº 2, 4, 6)."


def test_effective_status_rules() -> None:
    pending = _item(1, status=PENDING)
    assert effective_status(pending) is RowStatus.PENDING
    assert (
        effective_status(pending.model_copy(update={"review": ReviewDecision.ACCEPTED}))
        is RowStatus.CONFIRMED
    )
    assert effective_status(pending.model_copy(update={"origin": Origin.MANUAL})) is RowStatus.CONFIRMED
    assert effective_status(pending.model_copy(update={"review": ReviewDecision.REJECTED})) is None


def test_summary_sentences_and_plurals() -> None:
    both = _view([_item(1), _item(2), _item(3, status=PENDING)]).summary
    assert both == (
        "En la revisión de entrada se han registrado 3 desperfectos: 2 confirmados y 1 pendiente de verificar."
    )
    assert "1 desperfecto: 1 confirmado." in _view([_item(1)]).summary
    only_pending = _view([_item(1, status=PENDING), _item(2, status=PENDING)]).summary
    assert "2 pendientes de verificar." in only_pending
    assert " y " not in only_pending.split(":")[1]


def test_zero_damages_ok_walkaround_says_none() -> None:
    assert "no se han apreciado desperfectos" in _view([]).summary


def test_low_confidence_adds_inconclusive_and_never_claims_clean_when_empty() -> None:
    empty = _view([], Status.LOW_CONFIDENCE)
    assert "poco concluyente" in empty.summary
    assert "no se han apreciado" not in empty.summary
    some = _view([_item(1)], Status.LOW_CONFIDENCE)
    assert some.inconclusive_note is not None and "poco concluyente" in some.inconclusive_note


def test_missing_walkaround_raises() -> None:
    with pytest.raises(NoWalkaround):
        build_intake_view(Inspection(inspection_id="i1", created_at=NOW))


@pytest.mark.parametrize("status", [Status.UNMEASURABLE, Status.ERROR])
def test_failed_walkaround_raises(status: Status) -> None:
    with pytest.raises(WalkaroundUnusable):
        _view([], status)


def test_clean_line_excludes_zones_of_displayed_damages_and_unseen_line() -> None:
    clean = [
        CarZone(part=CarPart.BONNET, side=Side.CENTRE),
        CarZone(part=CarPart.REAR_DOOR, side=Side.RIGHT),
        CarZone(part=CarPart.ROOF, side=Side.CENTRE),
    ]
    unseen = [CarZone(part=CarPart.SILL, side=Side.LEFT)]
    view = _view([_item(1)], clean_zones=clean, unseen_zones=unseen)
    assert view.clean_line is not None
    assert "capó" in view.clean_line and "techo" in view.clean_line and "puerta" not in view.clean_line
    assert view.unseen_line is not None and view.unseen_line.startswith("No se ha podido revisar:")
    assert _view([_item(1)]).clean_line is None


def test_pin_fallback_chain_diagram_zone_none() -> None:
    explicit = _item(1, diagram=DiagramPoint(x=0.1, y=0.2))
    by_zone = _item(2)
    unplaceable = _item(3, zone=CarZone(part=CarPart.FRONT_DOOR))  # side-dependent part with no side
    view = _view([explicit, by_zone, unplaceable])
    pins = {p.number: p for p in view.pins}
    assert (pins[1].x, pins[1].y) == (0.1, 0.2)
    assert 2 in pins and 3 not in pins
    assert view.no_pin_note == "Sin posición en el diagrama: nº 3."
    assert [r.has_pin for r in view.rows] == [True, True, False]


def test_pin_shape_status_follows_effective_status() -> None:
    view = _view([_item(1), _item(2, status=PENDING)])
    assert [p.status for p in view.pins] == [RowStatus.CONFIRMED, RowStatus.PENDING]


def test_spread_pins_is_deterministic_separates_and_stays_in_unit_square() -> None:
    points = [(0.5, 0.5)] * 5 + [(0.0, 0.0), (1.0, 1.0), (0.0, 0.0)]
    first = spread_pins(points)
    assert first == spread_pins(points)
    assert len(first) == len(points)
    assert all(0.0 <= x <= 1.0 and 0.0 <= y <= 1.0 for x, y in first)
    assert len(set(first)) == len(first)


def test_spread_pins_leaves_distant_pins_untouched() -> None:
    assert spread_pins([(0.2, 0.2), (0.8, 0.8)]) == [(0.2, 0.2), (0.8, 0.8)]
    assert spread_pins([]) == []


def test_fingerprint_changes_with_review_status_and_note() -> None:
    def fp(second: DamageItem) -> str:
        return sheet_fingerprint(_walk([_item(1), second]))

    base = fp(_item(2))
    assert fp(_item(2, review_note="solo una nota")) != base  # the note is printed on the sheet
    assert fp(_item(2, review=ReviewDecision.REJECTED)) != base
    assert fp(_item(2, status=PENDING)) != base
    assert fp(_item(2, review=ReviewDecision.ACCEPTED)) == base  # confirmed stays confirmed


def test_conformity_states_unsigned_signed_stale() -> None:
    inspection = _inspection([_item(1), _item(2, status=PENDING)])
    assert inspection.walkaround is not None
    fingerprint = sheet_fingerprint(inspection.walkaround)
    unsigned = build_intake_view(inspection).conformity
    assert unsigned.state is SigState.UNSIGNED and unsigned.state_text == "Pendiente de firma"
    assert unsigned.needs_pending_tick
    info = ConformityInfo(
        signed_at=NOW, sheet_fingerprint=fingerprint, customer_name="Ana", accepted_pending=True
    )
    signed = build_intake_view(inspection, info).conformity
    assert signed.state is SigState.SIGNED and signed.state_text is None
    assert signed.signed_at_text == "29/11/2026 14:35"
    stale = build_intake_view(inspection, ConformityInfo(signed_at=NOW, sheet_fingerprint="old")).conformity
    assert stale.state is SigState.STALE and stale.state_text is not None
    assert "firmar de nuevo" in stale.state_text and stale.signed_at_text is None


def test_no_confidence_number_or_signature_in_json() -> None:
    text = _view([_item(1, confidence=0.87)]).model_dump_json()
    assert "0.87" not in text and "confidence" not in text and "signature" not in text


def test_reliability_words_bands_and_manual() -> None:
    def rel(**kw: object) -> str:
        return _view([_item(1, **kw)]).rows[0].reliability_text

    assert rel(confidence=0.9) == "Alta"
    assert rel(confidence=0.6) == "Media"
    assert rel(confidence=0.2) == "Baja"
    assert rel(review=ReviewDecision.ACCEPTED) == "Confirmada por recepción"
    assert rel(origin=Origin.MANUAL) == "Añadido por recepción"


def test_seen_text_variants_and_severity() -> None:
    ranges = [TimeRange(start_s=18.0, end_s=20.0), TimeRange(start_s=12.4, end_s=18.0)]
    row = _view([_item(1, seen=ranges, severity=Severity.MODERATE)]).rows[0]
    assert row.seen_text == "Visible en el vídeo: 0:12" + chr(0x2013) + "0:18 y en otros tramos"
    assert row.severity_text == "Moderada"
    assert _view([_item(1, seen_whole_video=True)]).rows[0].seen_text == "Visible durante todo el vídeo"
    unknown = _view([_item(1)]).rows[0]
    assert unknown.seen_text is None and unknown.severity_text is None


def test_pending_row_has_explanation_and_confirmed_does_not() -> None:
    view = _view([_item(1), _item(2, status=PENDING)])
    assert view.rows[0].pending_explain is None
    assert view.rows[1].pending_explain is not None
    assert view.rows[1].status_label == "Pendiente de verificar"


def test_evidence_refs_and_bbox_come_from_best_evidence() -> None:
    ev = Evidence(
        timestamp_s=1.0,
        frame_ref="l5/c/f1.jpg",
        crop_ref="l5/c/c1.jpg",
        bbox=BBox(x=0.1, y=0.1, w=0.2, h=0.2),
    )
    rows = _view([_item(1, evidence=[ev]), _item(2)]).rows
    assert (rows[0].overview_ref, rows[0].crop_ref) == ("l5/c/f1.jpg", "l5/c/c1.jpg")
    assert rows[0].bbox is not None and rows[1].overview_ref is None and rows[1].bbox is None


def test_mock_banner_for_mock_item_or_flag() -> None:
    assert _view([_item(1)]).mock_banner is None
    by_item = _view([_item(1, origin=Origin.MOCK)])
    assert by_item.is_mock and by_item.mock_banner == "DATOS DE PRUEBA - no válido para el cliente"
    assert _view([_item(1, flags=[Flag(code=FlagCode.MOCK_DATA)])]).is_mock


def test_header_fields_branding_and_blanks() -> None:
    view = build_intake_view(
        _inspection([]), None, ReportBranding(workshop_name="Taller Pepe", footer_note="Pie")
    )
    values = {f.label: f.value for f in view.fields}
    assert values["Matrícula"] == "1234ABC" and values["Kilómetros"] == "12000 km"
    assert values["Color"] is None and values["Cliente"] is None
    assert values["Centro"] == "Taller Pepe" and view.footer == "Pie"
    assert re.fullmatch(r"\d\d/\d\d/\d{4}", view.date_text)


def test_fingerprint_covers_everything_the_customer_signs() -> None:
    base_zone = CarZone(part=CarPart.ROOF)
    ev = Evidence(timestamp_s=1.0, frame_ref="a.jpg")
    base = sheet_fingerprint(_walk([_item(1, evidence=[ev])], clean_zones=[base_zone]))
    variants = {
        "clean_zones": _walk([_item(1, evidence=[ev])], clean_zones=[]),
        "unseen_zones": _walk([_item(1, evidence=[ev])], clean_zones=[base_zone], unseen_zones=[base_zone]),
        "description": _walk([_item(1, evidence=[ev], description_es="Otra")], clean_zones=[base_zone]),
        "severity": _walk([_item(1, evidence=[ev], severity=Severity.SEVERE)], clean_zones=[base_zone]),
        "evidence": _walk(
            [_item(1, evidence=[Evidence(timestamp_s=1.0, frame_ref="b.jpg")])], clean_zones=[base_zone]
        ),
        "status": _walk([_item(1, evidence=[ev])], Status.LOW_CONFIDENCE, clean_zones=[base_zone]),
        "hero": _walk([_item(1, evidence=[ev])], clean_zones=[base_zone], hero_frame=ev),
    }
    for name, walk in variants.items():
        assert sheet_fingerprint(walk) != base, name


def test_stale_state_blanks_customer_words_everywhere() -> None:
    inspection = _inspection([_item(1)])
    info = ConformityInfo(
        signed_at=NOW,
        sheet_fingerprint="old",
        customer_name="Zzyzx Qwertyuiop",
        receptionist_name="Recep",
        observations="obs-unique-9",
    )
    view = build_intake_view(inspection, info)
    assert view.conformity.state is SigState.STALE
    assert view.conformity.customer_name is None and view.conformity.observations is None
    assert next(f for f in view.fields if f.label == "Cliente").value is None
    text = view.model_dump_json()
    assert "Zzyzx" not in text and "obs-unique-9" not in text


def test_zero_rows_with_unseen_zones_never_claims_clean_vehicle() -> None:
    view = _view([], unseen_zones=[CarZone(part=CarPart.ROOF)])
    assert view.summary == "No se han apreciado desperfectos en las zonas revisadas."
    assert "vehículo" not in view.summary and view.unseen_line is not None
    clean = _view([])
    assert "en el vehículo" in clean.summary


def test_discarded_count_matches_rejected_items() -> None:
    view = _view(
        [_item(1), _item(2, review=ReviewDecision.REJECTED), _item(3, review=ReviewDecision.REJECTED)]
    )
    assert view.discarded_count == 2 and view.discarded_line is not None
    assert _view([_item(1)]).discarded_count == 0
