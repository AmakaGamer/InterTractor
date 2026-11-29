"""Coarse-to-fine damage location (L5): zoom on the detect box, ask for a tight box inside the zoom, map it back.

The detect call sees several frames at once and its boxes are often off (on the wheel, the ground, or copied between
frames). Here the best evidence frame of each final damage is cropped generously around that rough box and the model
is asked, with one image, where exactly the damage is. Every damage always ends with a box (D-042: a circle is
mandatory, as accurate as possible). Outcomes:

* ``REFINED``: a plausible box inside the zoom -> it replaces the rough box (circle and crop move there).
* ``VAGUE``: the model boxes most of the zoom -> that broad box is used (it is on the right area).
* ``NOT_FOUND``: the model is unsure but, as asked, gives its best guess inside the zoom -> the guess is used.
* ``FAILED``: the call failed or the box is malformed -> the rough detect box is kept (no worse than before).

Experiment (.work/l5_localize, 2 cars / 15 damages, gpt-5.4-mini): about 4/15 rough boxes on the damage -> about 9/15
after zoom, 2 doubtful damages reported as not visible. Constants are guesses from that small set.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from enum import StrEnum
from typing import Final

from pydantic import BaseModel, Field

from rodi.contracts import BBox, CarPart, DamageType, Side
from rodi.damage.evidence import encode_jpeg, upscale_for_verify
from rodi.damage.frames import SelectedFrame, decode_jpeg
from rodi.damage.vlm_schema import load_prompt

REFINE_PROMPT_VERSION: Final = "l5-refine-v2"
ZOOM_MIN_SHORT_SIDE_SHARE: Final = (
    0.55  # experiment: smaller windows miss the damage when the rough box is off
)
ZOOM_BOX_FACTOR: Final = 2.0  # the window is at least twice the rough box
VAGUE_AREA_SHARE: Final = (
    0.5  # a box over half the zoom says "somewhere around here" (counted, still used; guess)
)
MIN_SIDE_SHARE: Final = 0.01  # a box thinner than 1% of the zoom is noise
SCALE: Final = 1000  # box_2d units


class RefineRead(BaseModel):
    """Model answer for one zoomed image."""

    visible: bool
    box_2d: list[int] = Field(min_length=4, max_length=4, description="[ymin, xmin, ymax, xmax], 0-1000")


class RefineOutcome(StrEnum):
    REFINED = "refined"
    NOT_FOUND = "not_found"
    VAGUE = "vague"
    FAILED = "failed"


@dataclass(frozen=True)
class Refined:
    outcome: RefineOutcome
    bbox: BBox  # always a box: the model's (REFINED/VAGUE/NOT_FOUND guess) or the rough one (FAILED)


# The caller's model call: (prompt, jpeg) -> answer, or None when the call failed (budget/provider/invalid).
AskFn = Callable[[str, bytes], RefineRead | None]


def zoom_window(bbox: BBox, width_px: int, height_px: int) -> tuple[int, int, int]:
    """Square ``(x0, y0, side)`` inside the frame, centred on the rough box as far as the edges allow."""
    short = min(width_px, height_px)
    cx = (bbox.x + bbox.w / 2) * width_px
    cy = (bbox.y + bbox.h / 2) * height_px
    side = max(
        ZOOM_MIN_SHORT_SIDE_SHARE * short, ZOOM_BOX_FACTOR * max(bbox.w * width_px, bbox.h * height_px)
    )
    side_px = max(1, min(round(side), short))
    x0 = round(min(max(cx - side_px / 2, 0.0), width_px - side_px))
    y0 = round(min(max(cy - side_px / 2, 0.0), height_px - side_px))
    return x0, y0, side_px


def build_prompt(part: CarPart, side: Side | None, damage_type: DamageType) -> str:
    where = part.value.replace("_", " ") + (f", {side.value} side of the car" if side is not None else "")
    claim = f"{damage_type.value.replace('_', ' ')} on the {where}"
    return f"{load_prompt('refine')}\n# Damage to locate\n{claim}\n"


def interpret(
    read: RefineRead, window: tuple[int, int, int], width_px: int, height_px: int
) -> tuple[RefineOutcome, BBox | None]:
    """Classify one answer and map its box to the frame; box ``None`` only for a malformed box (``FAILED``)."""
    y1, x1, y2, x2 = (min(max(v, 0), SCALE) / SCALE for v in read.box_2d)
    if x2 - x1 < MIN_SIDE_SHARE or y2 - y1 < MIN_SIDE_SHARE:
        return RefineOutcome.FAILED, None
    x0, y0, side = window
    left = (x0 + x1 * side) / width_px
    top = (y0 + y1 * side) / height_px
    w = min((x2 - x1) * side / width_px, 1.0 - left)
    h = min((y2 - y1) * side / height_px, 1.0 - top)
    if w <= 0 or h <= 0:
        return RefineOutcome.FAILED, None
    box = BBox(x=left, y=top, w=w, h=h)
    if not read.visible:
        return RefineOutcome.NOT_FOUND, box
    if (x2 - x1) * (y2 - y1) > VAGUE_AREA_SHARE:
        return RefineOutcome.VAGUE, box
    return RefineOutcome.REFINED, box


def refine_location(
    frame: SelectedFrame,
    rough: BBox,
    part: CarPart,
    side: Side | None,
    damage_type: DamageType,
    ask: AskFn,
) -> Refined:
    """Zoom on ``rough`` in ``frame``, ask once, apply the rules. Never raises for model trouble (FAILED)."""
    img = decode_jpeg(frame)
    height_px, width_px = img.shape[:2]
    window = zoom_window(rough, width_px, height_px)
    x0, y0, s = window
    zoom = upscale_for_verify(img[y0 : y0 + s, x0 : x0 + s])
    read = ask(build_prompt(part, side, damage_type), encode_jpeg(zoom))
    if read is None:
        return Refined(RefineOutcome.FAILED, rough)
    outcome, box = interpret(read, window, width_px, height_px)
    return Refined(outcome, rough if box is None else box)
