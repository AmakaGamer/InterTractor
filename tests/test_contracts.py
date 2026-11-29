"""Contract invariants (D-009): every producer and consumer relies on these."""

from __future__ import annotations

from pathlib import Path

import pytest
from pydantic import ValidationError

from rodi import mocks
from rodi.contracts import (
    PUBLIC_MODELS,
    BBox,
    DamageStatus,
    Evidence,
    Inspection,
    Job,
    JobKind,
    JobState,
    Meta,
    Status,
    TimeRange,
    TreadCategory,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    WalkaroundResult,
    WearPattern,
    ZoneDepth,
    clamp_depth,
    interval_crosses_threshold,
    tread_category,
    updated,
    wear_pattern,
)

META = Meta(method="test")


def zone(z: TreadZone, depth: float | None, status: Status = Status.OK, u: float = 0.2) -> ZoneDepth:
    measured = depth is not None
    return ZoneDepth(
        zone=z,
        depth_mm=depth,
        uncertainty_mm=u if measured else None,
        confidence=0.8 if measured else 0.0,
        status=status,
    )


def tread(depths: tuple[float, float, float], **kw: object) -> TreadResult:
    zones = [
        zone(z, d) for z, d in zip((TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER), depths, strict=True)
    ]
    return TreadResult(element_id="FL", status=Status.OK, confidence=0.8, meta=META, zones=zones, **kw)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("depth", "expected"),
    [
        (0.0, TreadCategory.ILLEGAL),
        (1.59, TreadCategory.ILLEGAL),
        (1.6, TreadCategory.CHANGE),
        (2.99, TreadCategory.CHANGE),
        (3.0, TreadCategory.PLAN),
        (3.99, TreadCategory.PLAN),
        (4.0, TreadCategory.OK),
        (8.0, TreadCategory.OK),
    ],
)
def test_tread_category_matches_slide_thresholds(depth: float, expected: TreadCategory) -> None:
    assert tread_category(depth) is expected


def test_interval_crossing_a_threshold_needs_verification() -> None:
    assert interval_crosses_threshold(3.2, 0.4)
    assert not interval_crosses_threshold(5.5, 0.4)


@pytest.mark.parametrize(
    ("depths", "expected"),
    [
        ((5.0, 5.2, 5.1), WearPattern.EVEN),
        ((3.0, 5.0, 5.0), WearPattern.INNER_EDGE),
        ((5.0, 5.0, 3.5), WearPattern.OUTER_EDGE),
        ((3.0, 5.0, 3.0), WearPattern.BOTH_EDGES),
        ((6.0, 4.0, 6.0), WearPattern.CENTRE),
    ],
)
def test_wear_pattern(depths: tuple[float, float, float], expected: WearPattern) -> None:
    assert (
        wear_pattern(dict(zip((TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER), depths, strict=True)))
        is expected
    )


def test_tread_result_derives_min_mean_category_and_sorts_zones() -> None:
    result = TreadResult(
        element_id="FL",
        status=Status.OK,
        confidence=0.8,
        needs_verification=True,  # 2.9 +- 0.2 straddles 3.0
        meta=META,
        zones=[zone(TreadZone.OUTER, 2.94), zone(TreadZone.INNER, 4.8), zone(TreadZone.CENTRE, 5.0)],
    )
    assert [z.zone for z in result.zones] == [TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER]
    assert result.min_mm == 2.9
    assert result.mean_mm == 4.2
    assert result.category is TreadCategory.CHANGE
    assert result.zones[2].category is TreadCategory.CHANGE


def test_depths_are_stored_at_0_1_mm_resolution() -> None:
    assert zone(TreadZone.INNER, 4.86).depth_mm == 4.9


def test_inconsistent_derived_value_is_rejected_not_repaired() -> None:
    with pytest.raises(ValidationError, match="min_mm"):
        tread((4.0, 5.0, 6.0), min_mm=5.0)


def test_ok_tread_needs_all_three_zones() -> None:
    with pytest.raises(ValidationError, match="inner, centre and outer"):
        TreadResult(
            element_id="FL", status=Status.OK, confidence=0.8, meta=META, zones=[zone(TreadZone.INNER, 4)]
        )


def test_duplicate_zone_is_rejected() -> None:
    zones = [zone(TreadZone.INNER, 4), zone(TreadZone.INNER, 5), zone(TreadZone.OUTER, 5)]
    with pytest.raises(ValidationError, match="only once"):
        TreadResult(element_id="FL", status=Status.OK, confidence=0.8, meta=META, zones=zones)


def test_unmeasurable_zone_cannot_carry_a_depth() -> None:
    with pytest.raises(ValidationError, match="must not carry a depth"):
        ZoneDepth(zone=TreadZone.INNER, depth_mm=4.0, confidence=0.1, status=Status.UNMEASURABLE)


def test_partial_tread_with_one_unmeasurable_zone_is_allowed_when_low_confidence() -> None:
    zones = [
        zone(TreadZone.INNER, 4.0),
        zone(TreadZone.CENTRE, 5.0),
        zone(TreadZone.OUTER, None, Status.UNMEASURABLE),
    ]
    result = TreadResult(
        element_id="FL",
        status=Status.LOW_CONFIDENCE,
        needs_verification=True,
        confidence=0.4,
        meta=META,
        zones=zones,
    )
    assert result.min_mm == 4.0
    assert result.category is None  # never a traffic light from 2 of 3 zones
    assert result.wear is WearPattern.UNKNOWN


def test_unmeasurable_result_requires_a_reason() -> None:
    with pytest.raises(ValidationError, match="requires a reason"):
        TreadResult(element_id="FL", status=Status.UNMEASURABLE, confidence=0.0, meta=META)


def test_low_confidence_implies_needs_verification() -> None:
    with pytest.raises(ValidationError, match="needs_verification"):
        TyreCodeResult.model_validate(
            {**mocks.parse_tyre_code("x", element_id="c1").model_dump(), "status": "low_confidence"}
        )


def test_failed_factory_builds_valid_results() -> None:
    result = TyreCodeResult.failed(
        level=2, element_id="img1", status=Status.UNMEASURABLE, reason="blurry", method="x"
    )
    assert result.confidence == 0.0
    assert result.needs_verification
    assert result.spec is None
    with pytest.raises(ValueError, match="only for unmeasurable/error"):
        TreadResult.failed(element_id="FL", status=Status.OK, reason="x", method="x")


def test_ok_tyre_code_needs_a_spec() -> None:
    with pytest.raises(ValidationError, match="need a spec"):
        TyreCodeResult(level=1, element_id="c1", status=Status.OK, confidence=0.9, meta=META)


def test_unknown_fields_are_rejected() -> None:
    with pytest.raises(ValidationError, match="Extra inputs"):
        Meta.model_validate({"method": "x", "metod": "typo"})


@pytest.mark.parametrize("bad_id", ["", "../etc", "a b", "x" * 65, "_lead"])
def test_element_id_must_be_filename_safe(bad_id: str) -> None:
    with pytest.raises(ValidationError):
        TreadResult.failed(element_id=bad_id, status=Status.ERROR, reason="x", method="x")


def test_bbox_must_lie_inside_the_frame() -> None:
    with pytest.raises(ValidationError, match="inside the frame"):
        BBox(x=0.9, y=0.1, w=0.2, h=0.1)


def test_time_range_must_be_ordered() -> None:
    with pytest.raises(ValidationError, match="end_s"):
        TimeRange(start_s=5, end_s=2)


def test_damage_numbers_must_be_unique() -> None:
    result = mocks.analyse_walkaround(Path("v.mp4"), element_id="car")
    payload = result.model_dump()
    payload["damages"][1]["number"] = 1
    with pytest.raises(ValidationError, match="unique"):
        WalkaroundResult.model_validate(payload)


def test_inspection_rejects_duplicate_tyre_positions() -> None:
    with pytest.raises(ValidationError, match="only once"):
        Inspection(
            inspection_id="i1",
            created_at="2026-11-28T10:00:00Z",  # type: ignore[arg-type]
            tyres=[TyreInspection(position=TyrePosition.FL), TyreInspection(position=TyrePosition.FL)],
        )


def _all_mock_results() -> list[TyreCodeResult | TreadResult | WalkaroundResult]:
    out: list[TyreCodeResult | TreadResult | WalkaroundResult] = []
    for eid in [*(f"t{i}" for i in range(12)), "t_bad"]:
        out += [
            mocks.parse_tyre_code("205/55 R16 91V", element_id=eid),
            mocks.read_sidewall([Path(f"{eid}.jpg")], element_id=eid),
            mocks.measure_tread([Path(f"{eid}.jpg")], element_id=eid),
        ]
    out.append(mocks.analyse_walkaround(Path("v.mp4"), element_id="car"))
    return out


@pytest.mark.parametrize("result", _all_mock_results(), ids=lambda r: f"L{r.level}-{r.element_id}")
def test_every_result_round_trips_through_json(
    result: TyreCodeResult | TreadResult | WalkaroundResult,
) -> None:
    again = type(result).model_validate_json(result.model_dump_json())
    assert again == result


def test_job_result_is_discriminated_by_level() -> None:
    tread_result = mocks.measure_tread([Path("a.jpg")], element_id="FL")
    job = Job(job_id="j1", kind=JobKind.TREAD, state=JobState.DONE, progress=1.0, result=tread_result)
    assert isinstance(Job.model_validate_json(job.model_dump_json()).result, TreadResult)


def test_mocks_are_marked_and_cover_every_status_and_colour() -> None:
    results = _all_mock_results()
    assert all(r.origin == "mock" for r in results)
    assert {r.status for r in results} >= {Status.OK, Status.UNMEASURABLE}
    categories = {r.category for r in results if isinstance(r, TreadResult)}
    assert len(categories) >= 3
    damages = results[-1].damages  # type: ignore[union-attr]
    assert {d.status for d in damages} == set(DamageStatus)


@pytest.mark.parametrize("model", PUBLIC_MODELS, ids=lambda m: m.__name__)
def test_public_models_export_a_json_schema(model: type) -> None:
    assert model.model_json_schema()["title"] == model.__name__


def test_ok_status_with_an_unmeasured_zone_is_rejected() -> None:
    zones = [
        zone(TreadZone.INNER, None, Status.UNMEASURABLE),
        zone(TreadZone.CENTRE, 5),
        zone(TreadZone.OUTER, 5),
    ]
    with pytest.raises(ValidationError, match="every zone ok"):
        TreadResult(
            element_id="FL", status=Status.OK, confidence=0.8, needs_verification=True, meta=META, zones=zones
        )


def test_near_threshold_without_needs_verification_is_rejected() -> None:
    with pytest.raises(ValidationError, match="set needs_verification"):
        tread((1.7, 5.0, 5.0))


def test_rounding_across_the_legal_limit_forces_verification() -> None:
    """1.55 mm is stored as 1.6 (change) but the interval still reaches below 1.6 -> must be verified."""
    z = zone(TreadZone.INNER, 1.55, u=0.01)
    assert z.depth_mm == 1.6
    assert z.uncertainty_mm == 0.1  # rounded up, never down
    assert z.near_threshold


def test_measured_zone_needs_a_positive_uncertainty() -> None:
    with pytest.raises(ValidationError):
        zone(TreadZone.INNER, 5.0, u=0.0)
    with pytest.raises(ValidationError, match="uncertainty_mm"):
        ZoneDepth(zone=TreadZone.INNER, depth_mm=5.0, confidence=0.8, status=Status.OK)


def test_clamp_depth_flags_clamped_values() -> None:
    assert clamp_depth(5.0) == (5.0, None)
    value, flag = clamp_depth(-0.04)
    assert value == 0.0
    assert flag is not None
    assert flag.code == "value_clamped"


def test_updated_recomputes_derived_fields() -> None:
    result = tread((5.0, 5.0, 5.0))
    changed = updated(
        result, zones=[zone(z, 6.0) for z in (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)]
    )
    assert changed.min_mm == 6.0


def test_tyre_inspection_rejects_mismatched_positions() -> None:
    with pytest.raises(ValidationError, match="position"):
        TyreInspection(position=TyrePosition.FL, tread=tread((5, 5, 5), position=TyrePosition.RR))


@pytest.mark.parametrize("ref", ["../../.env", "/etc/passwd", "frames/../x.jpg"])
def test_artifact_refs_cannot_escape_the_artifact_root(ref: str) -> None:
    with pytest.raises(ValidationError):
        Evidence(timestamp_s=1.0, frame_ref=ref)


def test_tread_measurer_accepts_optional_zones_d043() -> None:
    """D-043 is additive: the old call and the call with one zone per photo give a valid, equal mock result."""
    from rodi.contracts import TreadZone

    photos = [Path("FL_inner.jpg"), Path("FL_2.jpg")]
    old = mocks.measure_tread(photos, element_id="FL")
    new = mocks.measure_tread(photos, element_id="FL", zones=[TreadZone.INNER, None])
    assert TreadResult.model_validate_json(new.model_dump_json()) == new
    assert new.model_dump(exclude={"meta"}) == old.model_dump(exclude={"meta"})
