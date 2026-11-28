"""Axle recommendation logic: pure, offline, synthetic inspections."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from rodi.contracts import (
    Axle,
    AxleAction,
    AxleRecommendation,
    DotCode,
    Flag,
    FlagCode,
    Inspection,
    Meta,
    Origin,
    Status,
    TreadCategory,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    TyreSpec,
    ZoneDepth,
)
from rodi.report.recommend import (
    AgeAdvice,
    WearAdvice,
    age_advice,
    inspection_has_mock,
    is_mock,
    recommend,
    tyre_category,
    tyres_with_wear_advice,
    wear_advice,
)

FL, FR, RL, RR, SPARE = (
    TyrePosition.FL,
    TyrePosition.FR,
    TyrePosition.RL,
    TyrePosition.RR,
    TyrePosition.SPARE,
)
_ZONES = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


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
        zs.append(ZoneDepth(zone=_ZONES[zones], confidence=0.0, status=Status.UNMEASURABLE, flags=[]))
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


def _tyre(pos: TyrePosition, tread: TreadResult | None) -> TyreInspection:
    return TyreInspection(position=pos, tread=tread)


def _insp(**treads: TreadResult | None) -> Inspection:
    return Inspection(
        inspection_id="i1",
        created_at=datetime(2026, 11, 28, tzinfo=UTC),
        tyres=[_tyre(TyrePosition(k), v) for k, v in treads.items()],
    )


def _by_axle(recs: list[AxleRecommendation]) -> dict[Axle, AxleRecommendation]:
    return {r.axle: r for r in recs}


def test_all_ok() -> None:
    recs = _by_axle(recommend(_insp(FL=_tread(6.0), FR=_tread(5.5), RL=_tread(5.0), RR=_tread(6.5))))
    assert set(recs) == {Axle.FRONT, Axle.REAR}
    for rec in recs.values():
        assert rec.action is AxleAction.NONE
        assert rec.positions == []
        assert not rec.needs_verification
        assert rec.reason_es


def test_one_axle_illegal_worst_tyre_decides_and_names_both() -> None:
    recs = _by_axle(recommend(_insp(FL=_tread(6.0), FR=_tread(5.5), RL=_tread(1.2), RR=_tread(5.0))))
    assert recs[Axle.FRONT].action is AxleAction.NONE
    rear = recs[Axle.REAR]
    assert rear.action is AxleAction.REPLACE_NOW
    assert rear.positions == [RL, RR]
    assert "trasero" in rear.reason_es


def test_mixed_axles_plan_front_change_rear() -> None:
    recs = _by_axle(recommend(_insp(FL=_tread(3.5), FR=_tread(6.0), RL=_tread(2.7), RR=_tread(2.9))))
    assert recs[Axle.FRONT].action is AxleAction.PLAN
    assert recs[Axle.FRONT].positions == [FL, FR]
    assert recs[Axle.REAR].action is AxleAction.REPLACE


def test_one_of_pair_missing_still_names_pair_and_verifies() -> None:
    recs = _by_axle(recommend(_insp(FL=_tread(2.0), RL=_tread(6.0), RR=_tread(6.0))))
    front = recs[Axle.FRONT]
    assert front.action is AxleAction.REPLACE
    assert front.positions == [FL, FR]
    assert front.needs_verification
    assert "FR" in front.reason_es
    assert not recs[Axle.REAR].needs_verification


def test_both_missing_none_and_verification() -> None:
    recs = _by_axle(recommend(_insp(RL=_tread(6.0), RR=_tread(6.0))))
    assert recs[Axle.FRONT].action is AxleAction.NONE
    assert recs[Axle.FRONT].needs_verification
    assert recs[Axle.FRONT].positions == []


def test_empty_inspection_does_not_crash() -> None:
    recs = recommend(_insp())
    assert [r.axle for r in recs] == [Axle.FRONT, Axle.REAR]
    assert all(r.needs_verification and r.action is AxleAction.NONE for r in recs)


def test_unmeasurable_tyre_does_not_decide_but_verifies() -> None:
    recs = _by_axle(recommend(_insp(FL=_unmeasurable(), FR=_tread(2.0), RL=_tread(6.0), RR=_tread(6.0))))
    front = recs[Axle.FRONT]
    assert front.action is AxleAction.REPLACE
    assert front.needs_verification
    assert front.positions == [FL, FR]


def test_both_unmeasurable_never_invents_action() -> None:
    recs = _by_axle(recommend(_insp(FL=_unmeasurable(), FR=_unmeasurable(), RL=None, RR=_tread(6.0))))
    assert recs[Axle.FRONT].action is AxleAction.NONE
    assert recs[Axle.FRONT].needs_verification
    assert recs[Axle.REAR].needs_verification  # RL has no tread


def test_spare_ignored() -> None:
    recs = recommend(_insp(FL=_tread(6.0), FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0), SPARE=_tread(0.5)))
    assert len(recs) == 2
    assert all(r.action is AxleAction.NONE and not r.needs_verification for r in recs)


def test_manual_values_clear_of_threshold_are_not_doubtful() -> None:
    def manual(depth: float) -> TreadResult:
        return _tread(depth, origin=Origin.MANUAL)

    recs = _by_axle(recommend(_insp(FL=manual(5.0), FR=manual(5.0), RL=manual(2.5), RR=manual(5.0))))
    assert recs[Axle.FRONT].action is AxleAction.NONE
    assert not recs[Axle.FRONT].needs_verification
    assert recs[Axle.REAR].action is AxleAction.REPLACE
    assert not recs[Axle.REAR].needs_verification


def test_manual_straddling_threshold_needs_verification() -> None:
    manual = _tread(3.0, unc=0.3, origin=Origin.MANUAL)
    recs = _by_axle(recommend(_insp(FL=manual, FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0))))
    assert recs[Axle.FRONT].needs_verification


def test_near_threshold_zone_needs_verification() -> None:
    near = _tread(1.7, unc=0.3)
    recs = _by_axle(recommend(_insp(FL=near, FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0))))
    assert recs[Axle.FRONT].needs_verification
    assert recs[Axle.FRONT].action is AxleAction.REPLACE


def test_low_confidence_needs_verification() -> None:
    recs = _by_axle(
        recommend(_insp(FL=_tread(5.0, confidence=0.3), FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0)))
    )
    assert recs[Axle.FRONT].needs_verification


def test_incomplete_tyre_uses_min_of_measured_and_verifies() -> None:
    partial = _tread((2.0, 5.0, 5.0), zones=2)
    assert partial.category is None
    assert tyre_category(partial) == (TreadCategory.CHANGE, True)
    recs = _by_axle(recommend(_insp(FL=partial, FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0))))
    assert recs[Axle.FRONT].action is AxleAction.REPLACE
    assert recs[Axle.FRONT].needs_verification


def test_tyre_category_unmeasurable() -> None:
    assert tyre_category(None) == (None, False)
    assert tyre_category(_unmeasurable()) == (None, False)
    assert tyre_category(_tread(5.0)) == (TreadCategory.OK, False)


def test_mock_detected_by_origin_or_flag() -> None:
    by_origin = _tyre(FL, _tread(6.0, origin=Origin.MOCK))
    by_flag = _tyre(FR, _tread(6.0, flags=[Flag(code=FlagCode.MOCK_DATA)]))
    real = _tyre(RL, _tread(6.0))
    assert is_mock(by_origin)
    assert is_mock(by_flag)
    assert not is_mock(real)
    assert not is_mock(_tyre(RR, None))
    when = datetime(2026, 1, 1, tzinfo=UTC)
    assert inspection_has_mock(Inspection(inspection_id="i", created_at=when, tyres=[real, by_flag]))
    assert not inspection_has_mock(Inspection(inspection_id="i", created_at=when, tyres=[real]))


def test_mock_tyre_needs_verification() -> None:
    recs = _by_axle(
        recommend(_insp(FL=_tread(6.0, origin=Origin.MOCK), FR=_tread(6.0), RL=_tread(6.0), RR=_tread(6.0)))
    )
    assert recs[Axle.FRONT].needs_verification
    assert not recs[Axle.REAR].needs_verification


@pytest.mark.parametrize(
    ("depths", "expected"),
    [
        ((5.0, 5.0, 5.0), WearAdvice.NONE),
        ((2.0, 5.0, 5.0), WearAdvice.ALIGNMENT),
        ((5.0, 5.0, 2.0), WearAdvice.ALIGNMENT),
        ((2.0, 5.0, 2.0), WearAdvice.LOW_PRESSURE),
        ((5.0, 2.0, 5.0), WearAdvice.HIGH_PRESSURE),
    ],
)
def test_wear_advice(depths: tuple[float, float, float], expected: WearAdvice) -> None:
    assert wear_advice(_tread(depths)) is expected


def test_wear_advice_degraded() -> None:
    assert wear_advice(None) is WearAdvice.NONE
    assert wear_advice(_unmeasurable()) is WearAdvice.NONE


def test_tyres_with_wear_advice_includes_only_uneven() -> None:
    tyres = [_tyre(FL, _tread((2.0, 5.0, 5.0))), _tyre(FR, _tread(5.0)), _tyre(RL, None)]
    assert tyres_with_wear_advice(tyres) == {FL: WearAdvice.ALIGNMENT}


def _with_age(age: float | None) -> TyreInspection:
    spec = TyreSpec(raw="205/55R16", dot=None if age is None else DotCode(raw="1520", age_years=age))
    side = TyreCodeResult(
        element_id="s", level=2, status=Status.OK, confidence=0.9, spec=spec, meta=Meta(method="test")
    )
    return TyreInspection(position=FL, sidewall=side)


def test_age_advice() -> None:
    assert age_advice(_with_age(2.0)) is AgeAdvice.OK
    assert age_advice(_with_age(6.0)) is AgeAdvice.OLD
    assert age_advice(_with_age(None)) is AgeAdvice.UNKNOWN
    assert age_advice(_tyre(FL, None)) is AgeAdvice.UNKNOWN


def test_every_recommendation_validates_against_contract() -> None:
    insp = _insp(FL=_tread(1.0), FR=_unmeasurable(), RL=_tread(3.5), RR=_tread(2.0, origin=Origin.MOCK))
    recs = recommend(insp)
    for rec in recs:
        assert AxleRecommendation.model_validate(rec.model_dump()) == rec
    full = Inspection.model_validate({**insp.model_dump(), "recommendations": [r.model_dump() for r in recs]})
    assert full.recommendations == recs
