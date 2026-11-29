"""Aggregation of damage candidates (synthetic data only)."""

from __future__ import annotations

import dataclasses

import pytest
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
    NEVER_CLEAN_PARTS,
    Candidate,
    CandidateSource,
    Decision,
    Verification,
    assess,
    build_items,
    clean_and_unseen_zones,
    cluster,
    decide,
    merge_split_clusters,
    score,
)
from rodi.damage.vlm_schema import Condition, DamageDetail, Verdict
from rodi.damage.zones import CANONICAL_ZONES
from rodi.errors import ContractError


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
    source: CandidateSource = CandidateSource.DETECT,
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
        source=source,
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
    cl = cluster(
        [
            cand(1.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
            cand(2.0, part=CarPart.FRONT_DOOR, side=Side.RIGHT),
        ]
    )
    assert len(cl) == 2


def test_unsided_candidate_joins_single_sided_cluster_only() -> None:
    assert (
        len(
            cluster(
                [
                    cand(1.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
                    cand(2.0, part=CarPart.FRONT_DOOR, side=None),
                ]
            )
        )
        == 1
    )
    assert (
        len(
            cluster(
                [
                    cand(1.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
                    cand(2.0, part=CarPart.FRONT_DOOR, side=Side.RIGHT),
                    cand(3.0, part=CarPart.FRONT_DOOR, side=None),
                ]
            )
        )
        == 3
    )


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
        (CarPart.TAILGATE, None): [(1.0, 0.9), (2.0, 0.8)],
        (CarPart.WINDSCREEN, None): [(1.0, 0.9), (2.0, 0.1)],  # only one sharp frame
        (CarPart.FRONT_BUMPER, Side.LEFT): [(1.0, 0.9), (2.0, 0.9)],
    }
    cl = cluster([cand(1.0, part=CarPart.FRONT_BUMPER, side=Side.LEFT)])
    clean, unseen = clean_and_unseen_zones(vis, cl)
    assert CarZone(part=CarPart.TAILGATE) in clean
    assert CarZone(part=CarPart.WINDSCREEN) in unseen
    assert CarZone(part=CarPart.FRONT_BUMPER, side=Side.LEFT) not in clean + unseen
    assert not [z for z in clean if z in unseen]


def test_top_surfaces_are_never_claimed_clean_however_well_seen() -> None:
    """E4c: bonnet/roof are seen at a grazing angle; a damage-free read there is not evidence of "no damage"."""
    sharp = [(float(t), 0.95) for t in range(20)]
    vis: dict[tuple[CarPart, Side | None], list[tuple[float, float]]] = {
        (CarPart.BONNET, None): sharp,
        (CarPart.ROOF, None): sharp,
        (CarPart.TAILGATE, None): sharp,
    }
    clean, unseen = clean_and_unseen_zones(vis, [])
    assert CarZone(part=CarPart.BONNET) in unseen and CarZone(part=CarPart.ROOF) in unseen
    assert not [z for z in clean if z.part in NEVER_CLEAN_PARTS]
    assert CarZone(part=CarPart.TAILGATE) in clean


def test_a_damage_on_the_bonnet_still_keeps_it_out_of_both_lists() -> None:
    vis: dict[tuple[CarPart, Side | None], list[tuple[float, float]]] = {(CarPart.BONNET, None): [(1.0, 0.9)]}
    clean, unseen = clean_and_unseen_zones(vis, cluster([cand(1.0, part=CarPart.BONNET, side=None)]))
    assert CarZone(part=CarPart.BONNET) not in clean + unseen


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


# --- E3a: split-cluster merges (V1 centre side, V2 cross-part, V3 bumper side flip) ---------------------------


def at(c: Candidate, x: float, y: float = 0.4) -> Candidate:
    """Same candidate with its bbox centred on (x, y)."""
    return dataclasses.replace(c, bbox=(x - 0.05, y - 0.05, 0.1, 0.1))


def _verified(ref: str) -> dict[str, Verification]:
    return {ref: Verification(ref, Verdict.DAMAGE, 0.95)}


def test_v1_centre_on_a_door_joins_the_sided_cluster() -> None:
    cands = [
        cand(1.0, part=CarPart.FRONT_DOOR, side=Side.CENTRE),
        cand(2.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
        cand(3.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
    ]
    out = cluster(cands)
    assert len(out) == 1
    assert out[0].side is Side.LEFT
    assert out[0].n_frames == 3


def test_v1_centre_on_a_bumper_is_kept() -> None:
    out = cluster([cand(1.0, part=CarPart.FRONT_BUMPER, side=Side.CENTRE)])
    assert [c.side for c in out] == [Side.CENTRE]


def _pair(
    part_b: CarPart = CarPart.REAR_WING,
    *,
    dx: float = 0.0,
    frames: int = 2,
    type_b: DamageType = DamageType.SCUFF,
) -> list[Candidate]:
    a = [at(cand(t, part=CarPart.REAR_BUMPER, side=Side.RIGHT, model_conf=0.9), 0.5) for t in (1.0, 2.0, 3.0)]
    b = [
        at(cand(t, part=part_b, side=Side.RIGHT, model_conf=0.5, damage_type=type_b), 0.5 + dx)
        for t in (1.0, 2.0, 3.0)[:frames]
    ]
    return [*a, *b]


def test_v2_neighbour_part_on_same_spot_in_two_frames_merges_to_heavier_part() -> None:
    out = cluster(_pair())
    assert len(out) == 1
    assert out[0].part is CarPart.REAR_BUMPER
    assert len(out[0].candidates) == 5


def test_v2_boxes_too_far_apart_stay_separate() -> None:
    assert len(cluster(_pair(dx=0.16))) == 2


def test_v2_single_shared_frame_stays_separate() -> None:
    assert len(cluster(_pair(frames=1))) == 2


def test_v2_different_damage_families_stay_separate() -> None:
    assert len(cluster(_pair(type_b=DamageType.DENT))) == 2


def test_v2_non_neighbour_parts_stay_separate() -> None:
    assert len(cluster(_pair(CarPart.FRONT_BUMPER))) == 2


def test_two_distinct_damages_in_one_frame_do_not_merge() -> None:
    cands = [at(cand(t, part=CarPart.REAR_BUMPER, side=Side.RIGHT), 0.2) for t in (1.0, 2.0)] + [
        at(cand(t, part=CarPart.REAR_WING, side=Side.RIGHT), 0.8) for t in (1.0, 2.0)
    ]
    assert len(cluster(cands)) == 2


def _flip(gap_s: float = 1.0, *, left_x: float = 0.5) -> list[Candidate]:
    right = [at(cand(float(t), part=CarPart.REAR_BUMPER, side=Side.RIGHT), 0.5) for t in range(1, 7)]
    left = [at(cand(6.0 + gap_s + k, part=CarPart.REAR_BUMPER, side=Side.LEFT), left_x) for k in range(2)]
    return [*right, *left]


def test_v3_bumper_side_flip_merges_with_low_side_confidence() -> None:
    out = cluster(_flip())
    assert len(out) == 1
    assert out[0].side is Side.RIGHT
    assert out[0].side_conf <= 0.5
    assert out[0].n_frames == 8


def test_v3_merged_item_is_never_confirmed_even_with_positive_verification() -> None:
    (merged,) = cluster(_flip())
    (assessed,) = assess([merged], {}, _verified(merged.ref))
    assert assessed.decision is not Decision.CONFIRMED
    (item,) = build_items([merged], {}, _verified(merged.ref))
    assert item.status is DamageStatus.PENDING_VERIFICATION
    assert "lado por confirmar" in item.description_es


def test_v3_long_gap_stays_separate() -> None:
    assert len(cluster(_flip(gap_s=3.0))) == 2


def test_v3_distinct_positions_in_the_same_frame_stay_separate() -> None:
    right = [at(cand(t, part=CarPart.REAR_BUMPER, side=Side.RIGHT), 0.2) for t in (1.0, 2.0, 3.0)]
    left = [at(cand(t, part=CarPart.REAR_BUMPER, side=Side.LEFT), 0.9) for t in (3.0, 4.0)]
    assert len(cluster([*right, *left])) == 2


def test_v3_never_merges_door_left_and_right() -> None:
    cands = [
        cand(1.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
        cand(2.0, part=CarPart.FRONT_DOOR, side=Side.RIGHT),
    ]
    assert len(cluster(cands)) == 2


def test_merge_is_deterministic_idempotent_and_loses_no_candidate() -> None:
    late = [dataclasses.replace(c, t_s=c.t_s + 20.0, frame_index=c.frame_index + 200) for c in _pair()]
    cands = [*_flip(), *late]
    first = cluster(cands)
    assert cluster(list(reversed(cands))) == first
    assert merge_split_clusters(first) == first
    assert len({c.ref for c in first}) == len(first)
    merged = sorted((c for cl in first for c in cl.candidates), key=repr)
    assert merged == sorted(cands, key=repr)


# --- E3a review fixes: regression tests ----------------------------------------------------------------------


def _bumper(times_s: list[float], side: Side, x: float = 0.5, **kw: object) -> list[Candidate]:
    return [at(cand(t, part=CarPart.REAR_BUMPER, side=side, **kw), x) for t in times_s]  # type: ignore[arg-type]


def test_v3_uses_the_closest_observation_gap_not_the_span() -> None:
    cands = [
        *_bumper([10.0, 11.0, 90.0, 91.0], Side.LEFT),
        *_bumper([50.0, 51.0], Side.RIGHT),
    ]
    assert len(cluster(cands)) == 2


def test_clean_zones_exclude_the_side_absorbed_by_a_v3_merge() -> None:
    cls = cluster([*_bumper([30.0, 31.0], Side.LEFT), *_bumper([32.0, 33.0], Side.RIGHT)])
    assert len(cls) == 1
    vis = {
        (CarPart.REAR_BUMPER, s): [(float(t), 0.9) for t in range(28, 36)]
        for s in (Side.LEFT, Side.RIGHT, Side.CENTRE)
    }
    clean, unseen = clean_and_unseen_zones(vis, cls)
    touched = {(z.part, z.side) for z in (*clean, *unseen)}
    assert (CarPart.REAR_BUMPER, Side.LEFT) not in touched
    assert (CarPart.REAR_BUMPER, Side.RIGHT) not in touched


def test_clean_zones_exclude_the_part_absorbed_by_a_v2_merge() -> None:
    cls = cluster(_pair())
    assert [c.part for c in cls] == [CarPart.REAR_BUMPER]
    vis = {(CarPart.REAR_WING, Side.RIGHT): [(float(t), 0.9) for t in range(0, 6)]}
    clean, unseen = clean_and_unseen_zones(vis, cls)
    assert all(z.part is not CarPart.REAR_WING or z.side is not Side.RIGHT for z in (*clean, *unseen))


def test_v3_blocks_two_spots_in_the_same_frames_even_on_different_sides() -> None:
    left = [at(cand(float(t), frame_index=t, part=CarPart.REAR_BUMPER, side=Side.LEFT), 0.25) for t in (1, 2)]
    centre = [
        at(cand(float(t), frame_index=t, part=CarPart.REAR_BUMPER, side=Side.CENTRE), 0.45) for t in (1, 2)
    ]
    assert len(cluster([*left, *centre])) == 2


def test_v3_makes_no_chain_merges() -> None:
    cands = [
        *_bumper([0.0, 1.0], Side.LEFT),
        *_bumper([2.5, 3.5], Side.CENTRE),
        *_bumper([5.0, 6.0], Side.RIGHT),
    ]
    out = cluster(cands)
    assert len(out) == 2
    assert sorted(len(c.candidates) for c in out) == [2, 4]


def test_v2_merged_item_is_never_confirmed_and_flags_the_part() -> None:
    (merged,) = cluster(_pair())
    assert merged.part_doubt
    (assessed,) = assess([merged], {}, _verified(merged.ref))
    assert assessed.decision is not Decision.CONFIRMED
    (item,) = build_items([merged], {}, _verified(merged.ref))
    assert item.status is DamageStatus.PENDING_VERIFICATION
    assert any(f.message == "pieza por confirmar" for f in item.flags)


def test_duplicate_refs_are_a_contract_error_not_a_silent_merge() -> None:
    one = cluster(_bumper([1.0, 2.0], Side.LEFT))[0]
    with pytest.raises(ContractError):
        merge_split_clusters([one, dataclasses.replace(one)])


def test_merge_result_does_not_depend_on_input_order() -> None:
    cands = [
        *_bumper([0.0, 1.0], Side.LEFT),
        *_bumper([2.5, 3.5], Side.CENTRE),
        *_bumper([5.0, 6.0], Side.RIGHT),
        *[dataclasses.replace(c, t_s=c.t_s + 30.0, frame_index=c.frame_index + 300) for c in _pair()],
    ]
    base = cluster(cands)
    clusters = cluster(cands)
    for order in (list(reversed(clusters)), clusters[1:] + clusters[:1]):
        assert merge_split_clusters(order) == base


# ------------------------------------------------------------------------------------------------ E3b: condition


def test_both_group_absorbs_left_and_right_of_symmetric_parts() -> None:
    cands = [
        cand(1.0, part=CarPart.MIRROR, side=Side.BOTH, damage_type=DamageType.FADED),
        cand(5.0, part=CarPart.MIRROR, side=Side.LEFT, damage_type=DamageType.FADED),
        cand(9.0, part=CarPart.MIRROR, side=Side.RIGHT, damage_type=DamageType.FADED),
    ]
    clusters = cluster(cands)
    assert [(c.part, c.side) for c in clusters] == [(CarPart.MIRROR, Side.BOTH)]
    assert len(clusters[0].candidates) == 3


def test_both_does_not_absorb_sides_of_non_symmetric_parts() -> None:
    cands = [
        cand(1.0, part=CarPart.FRONT_DOOR, side=Side.BOTH),
        cand(5.0, part=CarPart.FRONT_DOOR, side=Side.LEFT),
    ]
    assert sorted(c.side.value for c in cluster(cands) if c.side) == ["both", "left"]


def test_sideless_candidate_joins_the_both_group() -> None:
    cands = [
        cand(1.0, part=CarPart.HEADLIGHT, side=Side.BOTH, damage_type=DamageType.FADED),
        cand(4.0, part=CarPart.HEADLIGHT, side=None, damage_type=DamageType.FADED),
    ]
    clusters = cluster(cands)
    assert len(clusters) == 1 and clusters[0].side is Side.BOTH and len(clusters[0].candidates) == 2


def test_condition_only_cluster_is_never_confirmed_even_with_many_frames_and_positive_verify() -> None:
    cands = [
        cand(t, part=CarPart.HEADLIGHT, side=Side.BOTH, damage_type=DamageType.FADED, model_conf=0.95,
             side_conf=1.0, source=CandidateSource.CONDITION)
        for t in (1.0, 2.0, 3.0)
    ]  # fmt: skip
    cl = cluster(cands)[0]
    assert cl.n_detect_frames == 0
    ver = Verification(cl.ref, Verdict.DAMAGE, 0.95)
    assert decide(cl, 0.95, ver) is Decision.PENDING


def test_a_condition_frame_is_not_the_second_frame_that_confirms_a_detect_item() -> None:
    cands = [
        cand(1.0, part=CarPart.HEADLIGHT, side=Side.BOTH, damage_type=DamageType.FADED, side_conf=1.0),
        cand(2.0, part=CarPart.HEADLIGHT, side=Side.BOTH, damage_type=DamageType.FADED, side_conf=1.0,
             source=CandidateSource.CONDITION),
    ]  # fmt: skip
    cl = cluster(cands)[0]
    assert cl.n_frames == 2 and cl.n_detect_frames == 1
    assert decide(cl, 0.95, Verification(cl.ref, Verdict.DAMAGE, 0.95)) is Decision.PENDING


def test_mixed_sources_cluster_is_deterministic_and_keeps_every_candidate() -> None:
    cands = [
        cand(1.0, part=CarPart.MIRROR, side=Side.BOTH, damage_type=DamageType.FADED,
             source=CandidateSource.CONDITION),
        cand(2.0, part=CarPart.MIRROR, side=Side.LEFT, damage_type=DamageType.FADED),
        cand(3.0, part=CarPart.MIRROR, side=Side.RIGHT, damage_type=DamageType.FADED),
    ]  # fmt: skip
    a, b = cluster(cands), cluster(list(reversed(cands)))
    assert a == b
    assert sum(len(c.candidates) for c in a) == len(cands)


def _sharp_everywhere() -> dict[tuple[CarPart, Side | None], list[tuple[float, float]]]:
    frames = [(float(t), 0.9) for t in range(10)]
    return {(z.part, z.side): frames for z in CANONICAL_ZONES}


def test_neighbour_part_of_a_candidate_is_not_claimed_clean_but_unseen() -> None:
    """E5: a damage at a part boundary may be labelled on either part; never vouch for the neighbour."""
    cl = cluster([cand(1.0, part=CarPart.FRONT_DOOR, side=Side.LEFT)])
    clean, unseen = clean_and_unseen_zones(_sharp_everywhere(), cl)
    for part in (CarPart.REAR_DOOR, CarPart.SILL, CarPart.FRONT_WING):
        assert CarZone(part=part, side=Side.LEFT) in unseen
        assert CarZone(part=part, side=Side.LEFT) not in clean
    assert CarZone(part=CarPart.REAR_DOOR, side=Side.RIGHT) in clean  # other side untouched
    assert CarZone(part=CarPart.TAILGATE) in clean  # not a neighbour


def test_adjacent_bumper_third_is_not_claimed_clean() -> None:
    cl = cluster([cand(1.0, part=CarPart.FRONT_BUMPER, side=Side.LEFT)])
    clean, unseen = clean_and_unseen_zones(_sharp_everywhere(), cl)
    assert CarZone(part=CarPart.FRONT_BUMPER, side=Side.CENTRE) in unseen
    assert CarZone(part=CarPart.FRONT_BUMPER, side=Side.RIGHT) in clean  # not adjacent to the left third
    assert CarZone(part=CarPart.REAR_BUMPER, side=Side.CENTRE) in clean


def test_sideless_candidate_withdraws_neighbours_on_both_sides() -> None:
    cl = cluster([cand(1.0, part=CarPart.TAILGATE, side=None)])
    clean, unseen = clean_and_unseen_zones(_sharp_everywhere(), cl)
    for side in (Side.LEFT, Side.CENTRE, Side.RIGHT):
        assert CarZone(part=CarPart.REAR_BUMPER, side=side) in unseen
    assert not [z for z in clean if z in unseen]


def test_neighbour_rule_only_withdraws_clean_claims_never_items() -> None:
    cl = cluster(three_frames())
    vis = _sharp_everywhere()
    items = build_items(cl, vis, None)
    clean, unseen = clean_and_unseen_zones(vis, cl)
    assert len(items) == 1
    no_rule_clean, _ = clean_and_unseen_zones(vis, [])
    assert all(z in no_rule_clean for z in clean)
    assert len(clean) + len(unseen) == len(CANONICAL_ZONES) - 1  # only the damaged zone is in neither list
