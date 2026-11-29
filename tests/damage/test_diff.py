"""Check-in vs check-out diff (L5 extra): matching, honesty rules, determinism, CLI."""

from __future__ import annotations

import json
from pathlib import Path

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st

from rodi import cli
from rodi.contracts import (
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    InspectionKind,
    ReviewDecision,
    Side,
    Status,
    WalkaroundDiff,
    WalkaroundResult,
)
from rodi.damage import compare_walkarounds
from rodi.damage.diff import MIN_MATCH_SIMILARITY, confirmed_clean, damage_similarity


def _item(
    damage_id: str,
    part: CarPart,
    side: Side | None,
    damage_type: DamageType = DamageType.SCRATCH,
    *,
    confidence: float = 0.8,
    review: ReviewDecision = ReviewDecision.UNREVIEWED,
    status: DamageStatus = DamageStatus.CONFIRMED,
) -> DamageItem:
    return DamageItem(
        damage_id=damage_id,
        number=int(damage_id[1:]),
        zone=CarZone(part=part, side=side),
        damage_type=damage_type,
        description_es="desperfecto",
        confidence=confidence,
        status=status,
        review=review,
    )


def _result(
    element_id: str,
    damages: list[DamageItem],
    *,
    kind: InspectionKind = InspectionKind.CHECK_IN,
    status: Status = Status.OK,
    unseen: list[CarZone] | None = None,
    clean: list[CarZone] | None = None,
) -> WalkaroundResult:
    return WalkaroundResult(
        element_id=element_id,
        kind=kind,
        status=status,
        confidence=0.8,
        damages=damages,
        unseen_zones=unseen or [],
        clean_zones=clean or [],
        meta={"method": "test"},
        needs_verification=status is not Status.OK,
    )


def _out(damages: list[DamageItem], **kw: object) -> WalkaroundResult:
    return _result("car_out", damages, kind=InspectionKind.CHECK_OUT, **kw)  # type: ignore[arg-type]


def test_same_damages_all_match_and_nothing_is_new() -> None:
    damages = [
        _item("d1", CarPart.FRONT_BUMPER, Side.LEFT),
        _item("d2", CarPart.REAR_DOOR, Side.RIGHT, DamageType.DENT),
    ]
    diff = compare_walkarounds(_result("car_in", damages), _out(damages))
    assert {(m.check_in_id, m.check_out_id) for m in diff.matched} == {("d1", "d1"), ("d2", "d2")}
    assert diff.new_damage_ids == [] and diff.not_seen_damage_ids == []
    assert diff.meta.extra["comparable"] is True


def test_new_damage_on_another_panel_is_reported_as_new() -> None:
    before = [_item("d1", CarPart.FRONT_BUMPER, Side.LEFT)]
    after = [
        _item("d1", CarPart.FRONT_BUMPER, Side.LEFT),
        _item("d2", CarPart.REAR_DOOR, Side.RIGHT, DamageType.DENT),
    ]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert diff.new_damage_ids == ["d2"]
    assert [m.check_out_id for m in diff.matched] == ["d1"]


def test_ids_are_matched_by_content_not_by_id() -> None:
    before = [_item("d1", CarPart.FRONT_BUMPER, Side.LEFT), _item("d2", CarPart.TAILGATE, Side.CENTRE)]
    after = [_item("d1", CarPart.TAILGATE, Side.CENTRE), _item("d2", CarPart.FRONT_BUMPER, Side.LEFT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert {(m.check_in_id, m.check_out_id) for m in diff.matched} == {("d1", "d2"), ("d2", "d1")}


def test_opposite_sides_never_match() -> None:
    before = [_item("d1", CarPart.FRONT_DOOR, Side.LEFT)]
    after = [_item("d1", CarPart.FRONT_DOOR, Side.RIGHT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert diff.matched == [] and diff.new_damage_ids == ["d1"] and diff.not_seen_damage_ids == ["d1"]


def test_unrelated_damage_type_on_same_panel_is_new() -> None:
    before = [_item("d1", CarPart.HEADLIGHT, Side.LEFT, DamageType.FADED)]
    after = [_item("d1", CarPart.HEADLIGHT, Side.LEFT, DamageType.BROKEN_GLASS)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert diff.new_damage_ids == ["d1"]


def test_adjacent_panel_and_related_type_still_match_with_lower_confidence() -> None:
    before = [_item("d1", CarPart.FRONT_BUMPER, Side.RIGHT, DamageType.SCRATCH)]
    exact = [_item("d1", CarPart.FRONT_BUMPER, Side.RIGHT, DamageType.SCRATCH)]
    near = [_item("d1", CarPart.FRONT_WING, Side.RIGHT, DamageType.SCUFF)]
    exact_conf = compare_walkarounds(_result("car_in", before), _out(exact)).matched[0].confidence
    near_diff = compare_walkarounds(_result("car_in", before), _out(near))
    assert len(near_diff.matched) == 1
    assert near_diff.matched[0].confidence < exact_conf


def test_adjacent_panel_with_only_a_related_type_is_reported_as_new() -> None:
    # neighbour part x related family (0.70 x 0.60 = 0.42) is below the 0.45 threshold (D-037): a new chip next to an
    # old scratch on the neighbouring panel must not be absorbed by it.
    before = [_item("d1", CarPart.FRONT_BUMPER, Side.RIGHT, DamageType.SCRATCH)]
    after = [_item("d1", CarPart.FRONT_WING, Side.RIGHT, DamageType.CHIP)]
    assert damage_similarity(before[0], after[0]) < MIN_MATCH_SIMILARITY
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert diff.new_damage_ids == ["d1"]


def test_each_damage_is_matched_at_most_once_and_best_pair_wins() -> None:
    before = [_item("d1", CarPart.REAR_DOOR, Side.LEFT, DamageType.DENT)]
    after = [
        _item("d1", CarPart.REAR_WING, Side.LEFT, DamageType.DENT),  # neighbour panel
        _item("d2", CarPart.REAR_DOOR, Side.LEFT, DamageType.DENT),  # exact panel
    ]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert [(m.check_in_id, m.check_out_id) for m in diff.matched] == [("d1", "d2")]
    assert diff.new_damage_ids == ["d1"]


def test_rejected_check_out_items_are_ignored() -> None:
    after = [_item("d1", CarPart.ROOF, Side.CENTRE, review=ReviewDecision.REJECTED)]
    diff = compare_walkarounds(_result("car_in", []), _out(after))
    assert diff.matched == [] and diff.new_damage_ids == [] and diff.meta.extra["n_check_out"] == 0


def test_redetection_of_an_item_rejected_at_check_in_is_not_new() -> None:
    """A reflection the receptionist rejected at check-in shows up again at check-out: not new damage."""
    before = [_item("d1", CarPart.BONNET, Side.CENTRE, review=ReviewDecision.REJECTED)]
    after = [_item("d1", CarPart.BONNET, Side.CENTRE)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert diff.new_damage_ids == [] and diff.not_seen_damage_ids == []
    assert diff.meta.extra["matched_to_rejected_at_check_in"] == "d1"


def test_rejected_check_in_item_never_counts_as_not_seen() -> None:
    before = [_item("d1", CarPart.BONNET, Side.CENTRE, review=ReviewDecision.REJECTED)]
    diff = compare_walkarounds(_result("car_in", before), _out([]))
    assert diff.not_seen_damage_ids == [] and diff.meta.extra["n_check_in"] == 0


def test_both_sides_item_matches_a_right_side_item() -> None:
    """Check-in "retrovisores (los dos)" vs check-out right mirror: same defect, not new + not seen."""
    before = [_item("d1", CarPart.MIRROR, Side.BOTH)]
    after = [_item("d1", CarPart.MIRROR, Side.RIGHT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert len(diff.matched) == 1 and diff.new_damage_ids == []


@pytest.mark.parametrize("part", [CarPart.FRONT_BUMPER, CarPart.FRONT_DOOR, CarPart.MIRROR])
def test_unknown_side_matches_a_sided_item_on_every_part(part: CarPart) -> None:
    before = [_item("d1", part, None)]
    after = [_item("d1", part, Side.LEFT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert len(diff.matched) == 1 and diff.new_damage_ids == []


def test_corner_and_plain_zone_on_the_same_side_still_match() -> None:
    corner = DamageItem.model_validate(
        {
            **_item("d1", CarPart.REAR_BUMPER, Side.RIGHT).model_dump(),
            "zone": {"part": "rear_bumper", "side": "right", "detail_es": "esquina"},
        }
    )
    diff = compare_walkarounds(
        _result("car_in", [corner]), _out([_item("d1", CarPart.REAR_BUMPER, Side.RIGHT)])
    )
    assert len(diff.matched) == 1


def test_assignment_maximises_matches_instead_of_greedy_best_pair() -> None:
    """in {front door L, front wing L} vs out {front door L, rear door L}: 2 matches, nothing new."""
    before = [_item("d1", CarPart.FRONT_DOOR, Side.LEFT), _item("d2", CarPart.FRONT_WING, Side.LEFT)]
    after = [_item("d1", CarPart.FRONT_DOOR, Side.LEFT), _item("d2", CarPart.REAR_DOOR, Side.LEFT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert len(diff.matched) == 2 and diff.new_damage_ids == [] and diff.not_seen_damage_ids == []


def test_two_identical_candidates_mark_the_match_ambiguous() -> None:
    before = [_item("d1", CarPart.FRONT_DOOR, Side.LEFT)]
    after = [_item("d1", CarPart.FRONT_DOOR, Side.LEFT), _item("d2", CarPart.FRONT_DOOR, Side.LEFT)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert len(diff.matched) == 1 and len(diff.new_damage_ids) == 1
    assert diff.meta.extra["ambiguous_matches"] == diff.matched[0].check_out_id


def test_new_pending_items_are_named() -> None:
    after = [
        _item("d1", CarPart.ROOF, Side.CENTRE, status=DamageStatus.PENDING_VERIFICATION),
        _item("d2", CarPart.TAILGATE, Side.CENTRE),
    ]
    diff = compare_walkarounds(_result("car_in", []), _out(after))
    assert diff.meta.extra["new_pending_verification"] == "d1"


def test_large_dense_input_finishes_and_accounts_for_everything() -> None:
    before = [_item(f"d{i}", CarPart.FRONT_DOOR, Side.LEFT) for i in range(1, 21)]
    after = [_item(f"d{i}", CarPart.FRONT_DOOR, Side.LEFT) for i in range(1, 26)]
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    assert len(diff.matched) == 20 and len(diff.new_damage_ids) == 5


@pytest.mark.parametrize("bad", [Status.ERROR, Status.UNMEASURABLE])
@pytest.mark.parametrize("which", ["check_in", "check_out"])
def test_failed_walkaround_is_not_comparable_and_claims_nothing(bad: Status, which: str) -> None:
    damages = [_item("d1", CarPart.TAILGATE, Side.CENTRE)]
    failed = WalkaroundResult.failed(element_id="car_x", status=bad, reason="vídeo corrupto", method="test")
    ok_in, ok_out = _result("car_in", damages), _out(damages)
    diff = compare_walkarounds(failed, ok_out) if which == "check_in" else compare_walkarounds(ok_in, failed)
    assert diff.meta.extra["comparable"] is False
    assert "vídeo corrupto" in str(diff.meta.extra["reason"])
    assert diff.matched == [] and diff.new_damage_ids == [] and diff.not_seen_damage_ids == []


def test_new_damage_is_asserted_only_where_check_in_saw_the_zone_clean() -> None:
    clean = [CarZone(part=CarPart.BONNET)]  # bonnet seen clean; rear bumper never listed clean
    before = _result("car_in", [], clean=clean, unseen=[CarZone(part=CarPart.REAR_BUMPER, side=Side.RIGHT)])
    after = _out(
        [
            _item("d1", CarPart.REAR_BUMPER, Side.RIGHT, DamageType.DENT),
            _item("d2", CarPart.BONNET, Side.CENTRE),
            _item("d3", CarPart.FUEL_FLAP, Side.RIGHT),  # not a canonical zone: never confirmed clean
        ]
    )
    diff = compare_walkarounds(before, after)
    assert diff.new_damage_ids == ["d1", "d2", "d3"]
    assert diff.meta.extra["new_in_zone_not_confirmed_clean_at_check_in"] == "d1,d3"


def test_vanished_damage_is_hedged_unless_check_out_saw_the_zone_clean() -> None:
    before = _result(
        "car_in", [_item("d1", CarPart.MIRROR, Side.LEFT), _item("d2", CarPart.TAILGATE, Side.CENTRE)]
    )
    after = _out([], clean=[CarZone(part=CarPart.TAILGATE)])
    diff = compare_walkarounds(before, after)
    assert diff.not_seen_damage_ids == ["d1", "d2"]
    assert diff.meta.extra["not_seen_in_zone_not_confirmed_clean_at_check_out"] == "d1"


@pytest.mark.parametrize(
    ("side", "clean_sides", "expected"),
    [
        (Side.LEFT, [Side.LEFT], True),
        (Side.LEFT, [Side.RIGHT], False),
        (None, [Side.LEFT], False),  # unknown side: every canonical side must be clean
        (None, [Side.LEFT, Side.RIGHT], True),
        (Side.BOTH, [Side.LEFT], False),
        (Side.BOTH, [Side.LEFT, Side.RIGHT], True),
    ],
)
def test_confirmed_clean_needs_every_possible_side(
    side: Side | None, clean_sides: list[Side], expected: bool
) -> None:
    clean = [CarZone(part=CarPart.FRONT_DOOR, side=s) for s in clean_sides]
    assert confirmed_clean(CarZone(part=CarPart.FRONT_DOOR, side=side), clean) is expected


def test_low_confidence_input_is_compared_but_flagged() -> None:
    damages = [_item("d1", CarPart.ROOF, Side.CENTRE)]
    diff = compare_walkarounds(_result("car_in", damages, status=Status.LOW_CONFIDENCE), _out(damages))
    assert diff.meta.extra["comparable"] is True and "reason" in diff.meta.extra


def test_match_confidence_reflects_detection_confidence() -> None:
    sure = [_item("d1", CarPart.ROOF, Side.CENTRE, confidence=0.9)]
    unsure = [_item("d1", CarPart.ROOF, Side.CENTRE, confidence=0.3)]
    high = compare_walkarounds(_result("car_in", sure), _out(sure)).matched[0].confidence
    low = compare_walkarounds(_result("car_in", unsure), _out(unsure)).matched[0].confidence
    assert 0.0 < low < high <= 1.0


def test_diff_is_deterministic_and_validates_against_the_contract() -> None:
    before = [
        _item(f"d{i}", part, Side.LEFT)
        for i, part in enumerate([CarPart.FRONT_DOOR, CarPart.REAR_DOOR, CarPart.SILL], 1)
    ]
    after = list(reversed(before))
    a = compare_walkarounds(_result("car_in", before), _out(after))
    b = compare_walkarounds(_result("car_in", before), _out(after))
    assert a.model_dump_json() == b.model_dump_json()
    WalkaroundDiff.model_validate_json(a.model_dump_json())


_PARTS = st.sampled_from(list(CarPart))
_SIDES = st.sampled_from([*Side, None])
_TYPES = st.sampled_from(list(DamageType))


_REVIEWS = st.sampled_from(list(ReviewDecision))


@st.composite
def _items(draw: st.DrawFn) -> list[DamageItem]:
    n = draw(st.integers(min_value=0, max_value=6))
    return [
        _item(f"d{i}", draw(_PARTS), draw(_SIDES), draw(_TYPES), review=draw(_REVIEWS))
        for i in range(1, n + 1)
    ]


def _active_ids(items: list[DamageItem]) -> list[str]:
    return sorted(d.damage_id for d in items if d.review is not ReviewDecision.REJECTED)


@settings(max_examples=150, deadline=None)
@given(before=_items(), after=_items())
def test_every_damage_is_accounted_for_exactly_once(
    before: list[DamageItem], after: list[DamageItem]
) -> None:
    diff = compare_walkarounds(_result("car_in", before), _out(after))
    active_in = set(_active_ids(before))
    out_ids = [m.check_out_id for m in diff.matched] + diff.new_damage_ids
    in_ids = [m.check_in_id for m in diff.matched if m.check_in_id in active_in] + diff.not_seen_damage_ids
    assert sorted(out_ids) == _active_ids(after)
    assert sorted(in_ids) == _active_ids(before)
    assert len({m.check_in_id for m in diff.matched}) == len(diff.matched)
    assert all(0.0 <= m.confidence <= 1.0 for m in diff.matched)


@settings(max_examples=150, deadline=None)
@given(a=_items(), b=_items())
def test_similarity_is_symmetric_and_bounded(a: list[DamageItem], b: list[DamageItem]) -> None:
    for x in a:
        for y in b:
            s = damage_similarity(x, y)
            assert 0.0 <= s <= 1.0
            assert s == pytest.approx(damage_similarity(y, x))


def test_identical_damage_is_well_above_the_match_threshold() -> None:
    item = _item("d1", CarPart.FRONT_WHEEL, Side.RIGHT, DamageType.SCUFF)
    assert damage_similarity(item, item) == pytest.approx(1.0)
    assert MIN_MATCH_SIMILARITY < 1.0


# ------------------------------------------------------------------------------------------------- CLI


def _write(path: Path, result: WalkaroundResult) -> Path:
    path.write_text(result.model_dump_json(), encoding="utf-8")
    return path


def test_cli_diff_prints_one_json_and_writes_out_file(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _write(tmp_path / "in.json", _result("car_in", [_item("d1", CarPart.BONNET, Side.CENTRE)]))
    after = _write(
        tmp_path / "out.json",
        _out(
            [
                _item("d1", CarPart.BONNET, Side.CENTRE),
                _item("d2", CarPart.ROOF, Side.CENTRE, DamageType.DENT),
            ]
        ),
    )
    assert cli.main(["diff", str(before), str(after), "--out", str(tmp_path / "res")]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == 1
    diff = WalkaroundDiff.model_validate(json.loads(lines[0]))
    assert diff.new_damage_ids == ["d2"]
    assert (tmp_path / "res" / "diff_car_in__car_out.json").is_file()


@pytest.mark.parametrize("content", [None, "not json", '{"level": 2}'])
def test_cli_diff_rejects_missing_or_invalid_files(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], content: str | None
) -> None:
    good = _write(tmp_path / "in.json", _result("car_in", []))
    bad = tmp_path / "bad.json"
    if content is not None:
        bad.write_text(content, encoding="utf-8")
    assert cli.main(["diff", str(good), str(bad)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "bad.json" in captured.err


def test_cli_diff_needs_exactly_two_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    good = _write(tmp_path / "in.json", _result("car_in", []))
    assert cli.main(["diff", str(good)]) == 2
    assert "exactly two" in capsys.readouterr().err


def test_cli_diff_refuses_swapped_files(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    before = _write(tmp_path / "in.json", _result("car_in", []))
    after = _write(tmp_path / "out.json", _out([]))
    assert cli.main(["diff", str(after), str(before)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "swapped" in captured.err


def test_cli_diff_out_pointing_at_a_file_is_a_clean_error(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    before = _write(tmp_path / "in.json", _result("car_in", []))
    after = _write(tmp_path / "out.json", _out([]))
    blocker = tmp_path / "res"
    blocker.write_text("x", encoding="utf-8")
    assert cli.main(["diff", str(before), str(after), "--out", str(blocker)]) == 2
    captured = capsys.readouterr()
    assert captured.out == "" and "cannot write" in captured.err
