"""Tests for rodi.damage.orientation (car side from image geometry)."""

from __future__ import annotations

import pytest

from rodi.contracts import FlagCode, Side
from rodi.damage.orientation import (
    SIDE_CONF_MIN,
    ResolvedView,
    resolve_damage_side,
    resolve_views,
)
from rodi.damage.vlm_schema import (
    FrameRead,
    FrontOfCar,
    SurveyFrameRead,
    SurveyRead,
    ViewKind,
    WalkDirection,
)

V = ViewKind
F = FrontOfCar
R, L = F.IMAGE_RIGHT, F.IMAGE_LEFT


def _frame(no: int, view: ViewKind, foc: FrontOfCar = F.UNKNOWN) -> tuple[float, FrameRead]:
    read = FrameRead(
        frame_no=no, view=view, front_of_car=foc, visible_parts=[], image_problems=[], damages=[]
    )
    return float(no), read


def _route(*items: tuple[ViewKind, FrontOfCar]) -> list[tuple[float, FrameRead]]:
    return [_frame(i, v, f) for i, (v, f) in enumerate(items)]


def _survey(direction: WalkDirection, frames: list[SurveyFrameRead] | None = None) -> SurveyRead:
    return SurveyRead(
        car_visible=True,
        frames=frames or [],
        walk_direction=direction,
        loop_complete=True,
        conditions=[],
        paint_colour="unknown",  # type: ignore[arg-type]
        hero_frame_no=None,
    )


# front > right flank > rear > left flank (clockwise seen from above)
CLOCKWISE = [
    (V.FRONT, F.TOWARD_CAMERA),
    (V.SIDE, R),
    (V.SIDE, R),
    (V.REAR, F.AWAY_FROM_CAMERA),
    (V.SIDE, L),
    (V.SIDE, L),
    (V.WHEEL_CLOSEUP, F.UNKNOWN),
]


def test_clockwise_loop_resolves_both_flanks_and_closeup_inherits() -> None:
    out = resolve_views(_route(*CLOCKWISE), None)
    assert [r.side for r in out] == [None, Side.RIGHT, Side.RIGHT, None, Side.LEFT, Side.LEFT, Side.LEFT]
    assert out[1].side_conf >= SIDE_CONF_MIN
    assert out[-1].side_conf == out[-2].side_conf
    assert all(r.flags == () for r in out)


def test_reverse_route_gives_same_sides() -> None:
    reverse = [
        (V.REAR, F.AWAY_FROM_CAMERA),
        (V.SIDE, R),
        (V.SIDE, R),
        (V.FRONT, F.TOWARD_CAMERA),
        (V.SIDE, L),
        (V.SIDE, L),
    ]
    out = resolve_views(_route(*reverse), _survey(WalkDirection.COUNTER_CLOCKWISE))
    assert [r.side for r in out] == [None, Side.RIGHT, Side.RIGHT, None, Side.LEFT, Side.LEFT]
    assert all(not r.flags for r in out)


def test_start_mid_side_uses_open_first_pass() -> None:
    out = resolve_views(
        _route((V.SIDE, L), (V.SIDE, L), (V.REAR, F.AWAY_FROM_CAMERA), (V.SIDE, R), (V.SIDE, R)), None
    )
    assert [r.side for r in out] == [Side.LEFT, Side.LEFT, None, Side.RIGHT, Side.RIGHT]


def test_corner_views_vote_with_lower_weight_and_detail_inherits() -> None:
    out = resolve_views(_route((V.FRONT_CORNER, R), (V.SIDE, R), (V.DETAIL, F.UNKNOWN)), None)
    assert {r.side for r in out} == {Side.RIGHT}
    corner_only = resolve_views(_route((V.FRONT_CORNER, R)), None)
    assert corner_only[0].side is Side.RIGHT
    assert corner_only[0].side_conf < out[1].side_conf


def test_contradictory_passes_are_capped_and_flagged() -> None:
    out = resolve_views(
        _route((V.SIDE, R), (V.SIDE, R), (V.FRONT, F.TOWARD_CAMERA), (V.SIDE, R), (V.SIDE, R)), None
    )
    sides = [r for r in out if r.side is not None]
    assert len(sides) == 4
    for r in sides:
        assert r.side_conf <= 0.5
        assert r.flags and r.flags[0].code is FlagCode.READS_DISAGREE
        assert r.flags[0].field == "zone.side"


def test_front_then_rear_without_flank_does_not_trigger_alternation() -> None:
    out = resolve_views(
        _route((V.SIDE, R), (V.FRONT, F.TOWARD_CAMERA), (V.REAR, F.AWAY_FROM_CAMERA), (V.SIDE, R)), None
    )
    assert all(not r.flags for r in out)


def test_unknown_front_of_car_everywhere_gives_no_side() -> None:
    out = resolve_views(
        _route((V.SIDE, F.UNKNOWN), (V.SIDE, F.TOWARD_CAMERA), (V.WHEEL_CLOSEUP, F.UNKNOWN)), None
    )
    assert all(r.side is None and r.side_conf == 0.0 for r in out)
    assert out[0].flags[0].code is FlagCode.FIELD_MISSING


def test_split_vote_lowers_confidence() -> None:
    mixed = resolve_views(_route((V.SIDE, R), (V.SIDE, R), (V.SIDE, L)), None)
    clean = resolve_views(_route((V.SIDE, R), (V.SIDE, R), (V.SIDE, R)), None)
    assert mixed[0].side is Side.RIGHT
    assert mixed[0].side_conf < clean[0].side_conf


def test_tie_gives_no_side() -> None:
    out = resolve_views(_route((V.SIDE, R), (V.SIDE, L)), None)
    assert all(r.side is None for r in out)


def test_survey_walk_direction_contradiction_lowers_conf_and_flags() -> None:
    agree = resolve_views(_route(*CLOCKWISE), _survey(WalkDirection.CLOCKWISE))
    clash = resolve_views(_route(*CLOCKWISE), _survey(WalkDirection.COUNTER_CLOCKWISE))
    assert [r.side for r in agree] == [r.side for r in clash]
    assert all(not r.flags for r in agree)
    assert clash[1].side_conf < agree[1].side_conf
    assert clash[1].flags[0].code is FlagCode.READS_DISAGREE


def test_survey_frame_disagreement_lowers_only_that_frame() -> None:
    survey = _survey(WalkDirection.UNKNOWN, [SurveyFrameRead(frame_no=1, view=V.SIDE, front_of_car=L)])
    base = resolve_views(_route(*CLOCKWISE), None)
    out = resolve_views(_route(*CLOCKWISE), survey)
    assert out[1].side_conf < base[1].side_conf
    assert out[2].side_conf == base[2].side_conf


def test_unsorted_input_and_determinism() -> None:
    route = _route(*CLOCKWISE)
    assert resolve_views(list(reversed(route)), None) == resolve_views(route, None)
    assert resolve_views(route, None) == resolve_views(route, None)


def test_empty_input() -> None:
    assert resolve_views([], None) == []


def _anchor(view: ViewKind) -> ResolvedView:
    return ResolvedView(0.0, 0, view, None, 0.0, ())


@pytest.mark.parametrize(
    ("view", "cx", "expected"),
    [
        (V.FRONT, 0.1, Side.RIGHT),
        (V.FRONT, 0.9, Side.LEFT),
        (V.FRONT, 0.5, Side.CENTRE),
        (V.REAR, 0.1, Side.LEFT),
        (V.REAR, 0.9, Side.RIGHT),
        (V.REAR, 0.5, Side.CENTRE),
    ],
)
def test_front_and_rear_bbox_mirroring(view: ViewKind, cx: float, expected: Side) -> None:
    side, conf, flags = resolve_damage_side(_anchor(view), cx, None)
    assert side is expected
    assert conf >= SIDE_CONF_MIN
    assert flags == []


def test_bbox_near_threshold_is_less_confident_and_nan_is_unknown() -> None:
    _, near, _ = resolve_damage_side(_anchor(V.FRONT), 0.41, None)
    _, far, _ = resolve_damage_side(_anchor(V.FRONT), 0.05, None)
    assert near < far
    side, conf, flags = resolve_damage_side(_anchor(V.FRONT), float("nan"), None)
    assert (side, conf) == (None, 0.0)
    assert flags[0].code is FlagCode.FIELD_MISSING


def test_model_side_disagreement_lowers_conf_agreement_does_not() -> None:
    _, base, _ = resolve_damage_side(_anchor(V.FRONT), 0.1, None)
    _, same, f_same = resolve_damage_side(_anchor(V.FRONT), 0.1, Side.RIGHT)
    _, diff, f_diff = resolve_damage_side(_anchor(V.FRONT), 0.1, Side.LEFT)
    assert same == base and f_same == []
    assert diff < base and f_diff[0].code is FlagCode.READS_DISAGREE


def test_flank_view_inherits_pass_side_and_ignores_bbox() -> None:
    view = ResolvedView(1.0, 1, V.SIDE, Side.RIGHT, 0.9, ())
    assert resolve_damage_side(view, 0.05, None) == (Side.RIGHT, 0.9, [])
    unknown = ResolvedView(1.0, 1, V.SIDE, None, 0.0, ())
    assert resolve_damage_side(unknown, 0.05, Side.LEFT)[:2] == (None, 0.0)


# ------------------------------------------------------------------ regression: elisenda-like loop (C, 2026-11-29)
def _elisenda_like_loop() -> list[tuple[float, FrameRead]]:
    """Structure of a real OpenAI read of a RODI walk-around (front > left > rear > right > front), synthetic.

    It keeps the error the model really made: the opening front-LEFT corner frames say "front points image right".
    """
    a, u = F.AWAY_FROM_CAMERA, F.UNKNOWN
    items = (
        [(V.FRONT_CORNER, R)] * 5  # front-left corner, mislabelled by the model
        + [(V.SIDE, L)] * 11  # left flank
        + [(V.REAR_CORNER, L)] * 3
        + [(V.REAR, L)]
        + [(V.REAR, a)] * 3  # rear: the anchor
        + [(V.REAR_CORNER, a)] * 3
        + [(V.REAR_CORNER, u)] * 2
        + [(V.SIDE, u)] * 2
        + [(V.SIDE, R)] * 3  # right flank
        + [(V.FRONT_CORNER, R)] * 4
        + [(V.FRONT, R)] * 4  # front: anchor
    )
    return _route(*items)


def test_loop_with_mislabelled_front_corner_keeps_both_flanks_on_their_real_side() -> None:
    views = {v.frame_no: v for v in resolve_views(_elisenda_like_loop(), None)}
    assert views[10].side is Side.LEFT  # left flank
    assert views[31].side is Side.RIGHT  # right flank, the side of the real rear-right impact
    assert views[31].side_conf >= SIDE_CONF_MIN
    assert views[2].side_conf < SIDE_CONF_MIN  # the contradicted corner never yields a confident side


def test_rear_view_damage_on_the_image_right_is_the_cars_right() -> None:
    views = {v.frame_no: v for v in resolve_views(_elisenda_like_loop(), None)}
    side, conf, _ = resolve_damage_side(views[21], bbox_cx=0.8, model_side=None)
    assert side is Side.RIGHT and conf >= SIDE_CONF_MIN


def test_every_front_of_car_answer_mirrored_flips_every_side_consistently() -> None:
    """If a provider read front_of_car the other way round, sides flip consistently: document the risk."""
    mirrored = [
        (
            t_s,
            read.model_copy(update={"front_of_car": {R: L, L: R}.get(read.front_of_car, read.front_of_car)}),
        )
        for t_s, read in _elisenda_like_loop()
    ]
    views = {v.frame_no: v for v in resolve_views(mirrored, None)}
    assert views[31].side is Side.LEFT  # geometry alone cannot detect a global mirror (needs the anchors)
