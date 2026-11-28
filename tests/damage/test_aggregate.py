"""Aggregation of damage candidates (synthetic data only)."""

from __future__ import annotations

import dataclasses

from hypothesis import given
from hypothesis import strategies as st

from rodi.contracts import (
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    Evidence,
    Severity,
    Side,
)
from rodi.damage.aggregate import (
    MAX_EVIDENCE,
    Candidate,
    Decision,
    Verification,
    assess,
    build_items,
    clean_and_unseen_zones,
    cluster,
    score,
)
from rodi.damage.vlm_schema import Condition, DamageDetail, Verdict


def cand(
    t_s: float = 1.0,
    frame_index: int | None = None,
    part: CarPart = CarPart.FRONT_BUMPER,
    side: Side | None = Side.LEFT,
    damage_type: DamageType = DamageType.SCUFF,
    *,
    side_conf: float = 0.9,
    model_conf: float = 0.8,
    lookalike: bool = False,
    detail: DamageDetail = DamageDetail.NONE,
    rel_sharpness: float = 0.9,
) -> Candidate:
    return Candidate(
        t_s=t_s,
        frame_index=int(t_s * 10) if frame_index is None else frame_index,
        part=part,
        side=side,
        side_conf=side_conf,
        damage_type=damage_type,
        detail=detail,
        bbox=(0.4, 0.4, 0.1, 0.1),
        model_conf=model_conf,
        lookalike=lookalike,
        severity=Severity.MINOR,
        rel_sharpness=rel_sharpness,
    )


def visible(part: CarPart, side: Side | None, n: int = 5) -> dict[tuple[CarPart, Side | None], list]:  # type: ignore[type-arg]
    return {(part, side): [(float(i), 0.9) for i in range(n)]}


def ok(cl_ref: str, verdict: Verdict = Verdict.DAMAGE, conf: float = 0.9) -> dict[str, Verification]:
    return {cl_ref: Verification(cl_ref, verdict, conf)}


def three_frames() -> list[Candidate]:
    return [cand(t_s=t) for t in (1.0, 2.0, 3.0)]


def test_single_frame_reflection_is_never_confirmed() -> None:
    cl = cluster([cand(lookalike=True, model_conf=0.5)])
    vis = visible(CarPart.FRONT_BUMPER, Side.LEFT, 6)
    for ver in (None, ok(cl[0].ref, Verdict.UNSURE, 0.5), ok(cl[0].ref, Verdict.DAMAGE, 1.0)):
        (a,) = assess(cl, vis, ver)
        assert a.decision is not Decision.CONFIRMED
    items = build_items(cl, vis)
    assert all(i.status is DamageStatus.PENDING_VERIFICATION for i in items)


def test_three_frames_with_positive_verification_is_confirmed() -> None:
    cl = cluster(three_frames())
    vis = visible(CarPart.FRONT_BUMPER, Side.LEFT, 4)
    (item,) = build_items(cl, vis, ok(cl[0].ref))
    assert item.status is DamageStatus.CONFIRMED
    assert item.description_es == "Rozadura en el paragolpes delantero izquierdo"
    assert item.damage_id == "d01" and item.number == 1


def test_unverified_is_never_confirmed_and_flags_cap() -> None:
    cl = cluster(three_frames())
    vis = visible(CarPart.FRONT_BUMPER, Side.LEFT, 3)
    (item,) = build_items(cl, vis, None, verification_capped=True)
    assert item.status is DamageStatus.PENDING_VERIFICATION
    assert item.description_es.startswith("Posible rozadura")
    assert any(f.message == "no verificado" for f in item.flags)
    (plain,) = build_items(cl, vis, None)
    assert not any(f.message == "no verificado" for f in plain.flags)


def test_not_damage_verification_drops_and_zone_is_not_clean() -> None:
    cl = cluster(three_frames())
    vis = visible(CarPart.FRONT_BUMPER, Side.LEFT, 3)
    ver = ok(cl[0].ref, Verdict.NOT_DAMAGE, 0.9)
    assert build_items(cl, vis, ver) == []
    clean, _ = clean_and_unseen_zones(vis, cl)
    assert CarZone(part=CarPart.FRONT_BUMPER, side=Side.LEFT) not in clean


def test_side_doubt_never_confirmed_and_described() -> None:
    cl = cluster([cand(t_s=t, side_conf=0.4) for t in (1.0, 2.0, 3.0)])
    (item,) = build_items(cl, visible(CarPart.FRONT_BUMPER, Side.LEFT, 3), ok(cl[0].ref))
    assert item.status is DamageStatus.PENDING_VERIFICATION
    assert item.description_es.endswith(" (lado por confirmar)")
    assert any(f.field == "zone.side" for f in item.flags)


def test_left_and_right_headlight_faded_merge_into_both() -> None:
    cands = [
        cand(1.0, part=CarPart.HEADLIGHT, side=Side.LEFT, damage_type=DamageType.FADED),
        cand(2.0, part=CarPart.HEADLIGHT, side=Side.RIGHT, damage_type=DamageType.FADED),
    ]
    cl = cluster(cands)
    assert len(cl) == 1 and cl[0].side is Side.BOTH
    (item,) = build_items(cl, {})
    assert item.zone.side is Side.BOTH
    assert "ambos lados" in item.description_es


def test_non_symmetric_parts_do_not_merge_across_sides() -> None:
    cl = cluster([cand(1.0, side=Side.LEFT), cand(2.0, side=Side.RIGHT)])
    assert len(cl) == 2


def test_unsided_candidate_joins_single_sided_cluster_only() -> None:
    assert len(cluster([cand(1.0, side=Side.LEFT), cand(2.0, side=None)])) == 1
    assert len(cluster([cand(1.0, side=Side.LEFT), cand(2.0, side=Side.RIGHT), cand(3.0, side=None)])) == 3


def test_same_zone_at_start_and_end_gives_one_item_two_ranges() -> None:
    part = CarPart.FUEL_FLAP
    cands = [cand(0.0, part=part, side=Side.RIGHT), cand(74.0, part=part, side=Side.RIGHT)]
    cl = cluster(cands)
    assert len(cl) == 1
    (item,) = build_items(cl, {}, duration_s=75.0)
    assert len(item.seen) == 2
    assert item.seen[0].start_s == 0.0 and item.seen[1].end_s <= 75.0
    assert not item.seen_whole_video


def test_many_passes_is_whole_video() -> None:
    cands = [cand(t, part=CarPart.ROOF, side=None) for t in (2.0, 20.0, 40.0)]
    (item,) = build_items(cluster(cands), {}, duration_s=75.0)
    assert item.seen_whole_video


def test_family_merges_scratch_and_scuff_but_not_chip() -> None:
    cl = cluster([cand(1.0, damage_type=DamageType.SCRATCH), cand(2.0, damage_type=DamageType.SCUFF)])
    assert len(cl) == 1
    cl2 = cluster([cand(1.0, damage_type=DamageType.SCRATCH), cand(2.0, damage_type=DamageType.CHIP)])
    assert len(cl2) == 2


def test_clean_and_unseen_zones() -> None:
    vis: dict[tuple[CarPart, Side | None], list[tuple[float, float]]] = {
        (CarPart.BONNET, None): [(1.0, 0.9), (2.0, 0.8)],
        (CarPart.ROOF, None): [(1.0, 0.9), (2.0, 0.1)],  # only one sharp frame
        (CarPart.FRONT_BUMPER, Side.LEFT): [(1.0, 0.9), (2.0, 0.9)],
    }
    cl = cluster([cand(1.0, part=CarPart.FRONT_BUMPER, side=Side.LEFT)])
    clean, unseen = clean_and_unseen_zones(vis, cl)
    assert CarZone(part=CarPart.BONNET) in clean
    assert CarZone(part=CarPart.ROOF) in unseen
    assert CarZone(part=CarPart.FRONT_BUMPER, side=Side.LEFT) not in clean + unseen
    assert not [z for z in clean if z in unseen]


def test_numbering_by_diagram_and_stable_ids_by_time_and_determinism() -> None:
    cands = [
        cand(1.0, part=CarPart.REAR_BUMPER, side=Side.CENTRE),
        cand(5.0, part=CarPart.FRONT_BUMPER, side=Side.CENTRE),
    ]
    items = build_items(cluster(cands), {})
    by_part = {i.zone.part: i for i in items}
    assert by_part[CarPart.FRONT_BUMPER].number == 1  # front pins first (diagram y)
    assert by_part[CarPart.FRONT_BUMPER].damage_id == "d02"  # id follows first-seen time
    assert by_part[CarPart.REAR_BUMPER].damage_id == "d01"
    again = build_items(cluster(list(reversed(cands))), {})
    assert [i.model_dump() for i in items] == [i.model_dump() for i in again]


def test_items_validate_and_evidence_is_capped() -> None:
    ev = Evidence(timestamp_s=1.0, frame_ref="frames/a.jpg")
    (item,) = build_items(cluster(three_frames()), {}, evidence_lookup=lambda _c: [ev] * 5)
    assert len(item.evidence) == MAX_EVIDENCE
    assert DamageItem.model_validate(item.model_dump(mode="json")) == item


def test_empty_and_degraded_inputs_do_not_crash() -> None:
    assert cluster([]) == []
    assert build_items([], {}) == []
    clean, unseen = clean_and_unseen_zones({}, [])
    assert clean == [] and unseen  # nothing visible => everything unseen, nothing claimed clean
    weak = cluster([cand(rel_sharpness=0.0, model_conf=0.0)])
    assert build_items(weak, {}, conditions=[Condition.WET]) == []  # too weak to report
    assert assess(weak, {})[0].decision is Decision.DROP


@given(
    n=st.integers(1, 6),
    extra=st.integers(1, 4),
    conf=st.floats(0.0, 1.0),
    sharp=st.floats(0.0, 1.0),
    look=st.booleans(),
    visible_n=st.integers(0, 10),
    ver=st.sampled_from([None, Verdict.DAMAGE, Verdict.UNSURE, Verdict.NOT_DAMAGE]),
    wet=st.booleans(),
)
def test_agreeing_frames_never_lower_score_and_score_in_unit_range(
    n: int, extra: int, conf: float, sharp: float, look: bool, visible_n: int, ver: Verdict | None, wet: bool
) -> None:
    base = [cand(float(i), model_conf=conf, rel_sharpness=sharp, lookalike=look) for i in range(n)]
    more = [*base, *[dataclasses.replace(base[0], t_s=100.0 + i, frame_index=1000 + i) for i in range(extra)]]
    vis = visible(CarPart.FRONT_BUMPER, Side.LEFT, visible_n) if visible_n else {}
    conds = [Condition.WET] if wet else []
    cl_a, cl_b = cluster(base)[0], cluster(more)[0]
    verification = Verification(cl_a.ref, ver, 0.8) if ver is not None else None
    s_a = score(cl_a, vis, verification, conds)
    s_b = score(cl_b, vis, verification, conds)
    assert 0.0 <= s_a <= 1.0 and 0.0 <= s_b <= 1.0
    assert s_b >= s_a - 1e-12
