"""Car left/right from image geometry (L5), never from the model's guess about "left" or "right".

The vision model only reports image-space facts per frame (``view``, ``front_of_car``, damage bbox). This module
turns them into the car's side (``Side``) with a confidence:

* Observer outside, facing the car. Side view: the car's front pointing to image-RIGHT means we look at the car's
  RIGHT flank (standing at the right flank facing the car, the front is on our right); image-left => LEFT flank.
* Facing the car's front, its right side is on the image LEFT (bbox cx < 0.4 => RIGHT, > 0.6 => LEFT). Facing the
  rear it is mirrored (cx < 0.4 => LEFT, > 0.6 => RIGHT). Between the thresholds => CENTRE.
* Corners use the same ``front_of_car`` rule with less weight; close-ups/details inherit the enclosing pass.
* Frames between two front/rear views form a *pass*; the pass side is a confidence-weighted vote and its margin is
  ``side_conf``. In a loop, passes separated by a single front (or rear) view must be opposite sides, otherwise both
  are capped at ``SIDE_CONF_CAP_ON_CONFLICT`` and flagged ``reads_disagree`` on ``zone.side``.
* Second opinions (survey frames, survey walk direction, the model's own ``vehicle_side``) can only lower the
  confidence, never raise it. No evidence => ``side=None`` with confidence 0 (manual review), never a guess.

Pure and deterministic.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass

from rodi.contracts import Flag, FlagCode, Side
from rodi.damage.vlm_schema import FrameRead, FrontOfCar, SurveyRead, ViewKind, WalkDirection

logger = logging.getLogger(__name__)

SIDE_CONF_MIN = 0.7  # below this a damage can never be "confirmed" (plan section 2; guess, tuned on 4 cars)
SIDE_CONF_CAP_ON_CONFLICT = 0.5  # plan: contradictory passes => side_conf <= 0.5
SIDE_FIELD = "zone.side"

BBOX_RIGHT_BELOW = 0.4  # front view: cx below => car RIGHT (plan)
BBOX_LEFT_ABOVE = 0.6  # front view: cx above => car LEFT (plan)
BBOX_BASE_CONF = 0.9  # geometry from a clean front/rear view (guess)
BBOX_MARGIN_FULL = 0.1  # distance to a threshold at which the base confidence applies fully (guess)
BBOX_MIN_CONF_FACTOR = 0.6  # factor right on a threshold (guess)

SIDE_VIEW_WEIGHT = 1.0  # vote weight of a flank view (guess)
CORNER_VIEW_WEIGHT = 0.5  # corners show the flank at an angle (guess)
FULL_EVIDENCE_WEIGHT = 2.0  # total vote weight at which the margin is fully trusted (guess)
SURVEY_DISAGREE_FACTOR = 0.7  # survey frame / walk direction contradicts the pass (guess)
MODEL_DISAGREE_FACTOR = 0.6  # the model's own vehicle_side contradicts the geometry (guess)

_ANCHOR_VIEWS = frozenset({ViewKind.FRONT, ViewKind.REAR})
_VOTING_WEIGHTS = {
    ViewKind.SIDE: SIDE_VIEW_WEIGHT,
    ViewKind.FRONT_CORNER: CORNER_VIEW_WEIGHT,
    ViewKind.REAR_CORNER: CORNER_VIEW_WEIGHT,
}
_INHERITING_VIEWS = frozenset(
    {
        ViewKind.SIDE,
        ViewKind.FRONT_CORNER,
        ViewKind.REAR_CORNER,
        ViewKind.WHEEL_CLOSEUP,
        ViewKind.DETAIL,
    }
)
_SIDES = (Side.LEFT, Side.RIGHT)


@dataclass(frozen=True)
class ResolvedView:
    """One frame with its geometric car side (``None`` for front/rear views and frames without evidence)."""

    t_s: float
    frame_no: int
    view: ViewKind
    side: Side | None
    side_conf: float
    flags: tuple[Flag, ...] = ()


def _flag(message: str) -> Flag:
    return Flag(code=FlagCode.READS_DISAGREE, message=message, field=SIDE_FIELD)


def _flank_side(view: ViewKind, front_of_car: FrontOfCar) -> Side | None:
    """Car side seen in a flank/corner frame from where its front points in the image."""
    if view not in _VOTING_WEIGHTS:
        return None
    if front_of_car is FrontOfCar.IMAGE_RIGHT:
        return Side.RIGHT
    if front_of_car is FrontOfCar.IMAGE_LEFT:
        return Side.LEFT
    return None


def _opposite(side: Side) -> Side:
    return Side.LEFT if side is Side.RIGHT else Side.RIGHT


def _vote(frames: Sequence[FrameRead]) -> tuple[Side | None, float]:
    """Weighted vote -> (side, margin x evidence strength). No votes or a tie => (None, 0)."""
    totals = {Side.LEFT: 0.0, Side.RIGHT: 0.0}
    for frame in frames:
        side = _flank_side(frame.view, frame.front_of_car)
        if side is not None:
            totals[side] += _VOTING_WEIGHTS[frame.view]
    total = totals[Side.LEFT] + totals[Side.RIGHT]
    if total <= 0.0 or totals[Side.LEFT] == totals[Side.RIGHT]:
        return None, 0.0
    winner = Side.LEFT if totals[Side.LEFT] > totals[Side.RIGHT] else Side.RIGHT
    margin = abs(totals[Side.LEFT] - totals[Side.RIGHT]) / total
    return winner, margin * min(1.0, total / FULL_EVIDENCE_WEIGHT)


@dataclass
class _Pass:
    members: list[int]  # indices into the time-sorted frame list
    before: ViewKind | None  # anchor view (front/rear) just before the pass
    after: ViewKind | None  # anchor view just after
    side: Side | None = None
    conf: float = 0.0
    flags: list[Flag] | None = None

    def add_flag(self, flag: Flag) -> None:
        if self.flags is None:
            self.flags = []
        if flag not in self.flags:
            self.flags.append(flag)


def _segment(ordered: Sequence[tuple[float, FrameRead]]) -> tuple[list[_Pass], list[set[ViewKind]]]:
    """Split into passes; also return the set of anchor views between pass i and pass i+1."""
    passes: list[_Pass] = []
    between: list[set[ViewKind]] = []
    members: list[int] = []
    last_anchor: ViewKind | None = None
    gap: set[ViewKind] = set()  # anchors seen since the previous pass ended

    def close(after: ViewKind | None) -> None:
        nonlocal members, gap
        if not members:
            return
        if passes:
            between.append(set(gap))
        passes.append(_Pass(members=members, before=last_anchor, after=after))
        members, gap = [], set()

    for index, (_, frame) in enumerate(ordered):
        if frame.view in _ANCHOR_VIEWS:
            close(frame.view)
            gap.add(frame.view)
            last_anchor = frame.view
        else:
            members.append(index)
    close(None)
    return passes, between


def _survey_sides(survey: SurveyRead | None) -> dict[int, Side]:
    if survey is None:
        return {}
    sides: dict[int, Side] = {}
    for item in survey.frames:
        side = _flank_side(item.view, item.front_of_car)
        if side is not None:
            sides[item.frame_no] = side
    return sides


def _expected_by_route(walk: WalkDirection, anchor: ViewKind, *, is_before: bool) -> Side | None:
    """Side of the pass next to a front/rear view for a known walk direction (clockwise seen from above).

    Clockwise: front -> right -> rear -> left -> front. ``is_before`` = the anchor precedes the pass.
    """
    if walk is WalkDirection.UNKNOWN:
        return None
    clockwise = walk is WalkDirection.CLOCKWISE
    after_front_right = clockwise  # front then RIGHT flank when clockwise
    if is_before:
        right = after_front_right if anchor is ViewKind.FRONT else not after_front_right
    else:  # anchor follows the pass: reverse the route (rear -> left -> front, front-before is LEFT when clockwise)
        right = (not after_front_right) if anchor is ViewKind.FRONT else after_front_right
    return Side.RIGHT if right else Side.LEFT


def resolve_views(frames: Sequence[tuple[float, FrameRead]], survey: SurveyRead | None) -> list[ResolvedView]:
    """Resolve the car side of every frame (output sorted by time, then frame number)."""
    ordered = sorted(frames, key=lambda item: (item[0], item[1].frame_no))
    passes, between = _segment(ordered)

    for walk_pass in passes:
        walk_pass.side, walk_pass.conf = _vote([ordered[i][1] for i in walk_pass.members])

    # Loop alternation: neighbouring passes split by a single kind of anchor must be opposite sides.
    for i, anchors in enumerate(between):
        left_pass, right_pass = passes[i], passes[i + 1]
        if len(anchors) != 1 or left_pass.side is None or right_pass.side is None:
            continue
        if left_pass.side == right_pass.side:
            for walk_pass in (left_pass, right_pass):
                walk_pass.conf = min(walk_pass.conf, SIDE_CONF_CAP_ON_CONFLICT)
                walk_pass.add_flag(
                    _flag("consecutive passes resolved to the same side across a front/rear view")
                )

    # Survey route cross-check (walk direction) can only lower the confidence.
    if survey is not None:
        for walk_pass in passes:
            if walk_pass.side is None:
                continue
            anchor, is_before = (walk_pass.before, True) if walk_pass.before else (walk_pass.after, False)
            if anchor is None:
                continue
            expected = _expected_by_route(survey.walk_direction, anchor, is_before=is_before)
            if expected is not None and expected != walk_pass.side:
                walk_pass.conf *= SURVEY_DISAGREE_FACTOR
                walk_pass.add_flag(_flag("pass side contradicts the survey walk direction"))

    pass_of: dict[int, _Pass] = {i: p for p in passes for i in p.members}
    survey_sides = _survey_sides(survey)
    resolved: list[ResolvedView] = []
    for index, (t_s, frame) in enumerate(ordered):
        side: Side | None = None
        conf = 0.0
        flags: list[Flag] = []
        owner = pass_of.get(index)
        if owner is not None and frame.view in _INHERITING_VIEWS:
            side, conf = owner.side, owner.conf
            flags = list(owner.flags or [])
            if side is None:
                flags.append(
                    Flag(
                        code=FlagCode.FIELD_MISSING,
                        message="no flank evidence in this pass",
                        field=SIDE_FIELD,
                    )
                )
            else:
                seen = survey_sides.get(frame.frame_no)
                if seen is not None and seen != side:
                    conf *= SURVEY_DISAGREE_FACTOR
                    flags.append(_flag("survey frame reads the opposite side"))
        resolved.append(
            ResolvedView(
                t_s=t_s,
                frame_no=frame.frame_no,
                view=frame.view,
                side=side,
                side_conf=conf if side is not None else 0.0,
                flags=tuple(flags),
            )
        )
    return resolved


def _bbox_side(view: ViewKind, bbox_cx: float) -> tuple[Side, float] | None:
    if not math.isfinite(bbox_cx):
        return None
    if bbox_cx < BBOX_RIGHT_BELOW:
        side = Side.RIGHT if view is ViewKind.FRONT else Side.LEFT
    elif bbox_cx > BBOX_LEFT_ABOVE:
        side = Side.LEFT if view is ViewKind.FRONT else Side.RIGHT
    else:
        side = Side.CENTRE
    margin = min(abs(bbox_cx - BBOX_RIGHT_BELOW), abs(bbox_cx - BBOX_LEFT_ABOVE))
    factor = BBOX_MIN_CONF_FACTOR + (1.0 - BBOX_MIN_CONF_FACTOR) * min(1.0, margin / BBOX_MARGIN_FULL)
    return side, BBOX_BASE_CONF * factor


def resolve_damage_side(
    view: ResolvedView, bbox_cx: float, model_side: Side | None
) -> tuple[Side | None, float, list[Flag]]:
    """Car side of one damage: bbox position in front/rear views, the pass side elsewhere.

    ``model_side`` (the model's own opinion) is only a second opinion: disagreement lowers the confidence.
    """
    flags = list(view.flags)
    side: Side | None
    if view.view in _ANCHOR_VIEWS:
        found = _bbox_side(view.view, bbox_cx)
        if found is None:
            return (
                None,
                0.0,
                [*flags, Flag(code=FlagCode.FIELD_MISSING, message="invalid bbox", field=SIDE_FIELD)],
            )
        side, conf = found
    else:
        side, conf = view.side, view.side_conf
    if side is None:
        return None, 0.0, flags
    if model_side is not None and model_side != side:
        conf *= MODEL_DISAGREE_FACTOR
        flags.append(_flag(f"model vehicle_side={model_side.value} differs from geometry ({side.value})"))
    return side, conf, flags


__all__ = [
    "SIDE_CONF_MIN",
    "ResolvedView",
    "resolve_damage_side",
    "resolve_views",
]
