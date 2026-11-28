"""Internal response schemas, prompt loaders and prompt builders for the L5 vision-model calls.

Internal to ``rodi.damage``: the public output stays ``WalkaroundResult`` from ``rodi.contracts``. The model only
reports image-space facts (``view``, ``front_of_car``, boxes); car left/right is derived geometrically elsewhere.
Every field is required (nullable when optional, OpenAI strict mode), every list is capped, and there is
deliberately no free-text field: nothing the model writes can reach the report (injection and hallucination guard).

Prompts are split into a STABLE prefix (the packaged ``.md`` file, identical across calls so providers can cache
it) and a VARIABLE tail (frame labels, context) which the builders always append last.
"""

from __future__ import annotations

from collections.abc import Sequence
from enum import StrEnum
from importlib import resources
from typing import Final, NamedTuple

from pydantic import BaseModel, ConfigDict, Field

from rodi.contracts import CarPart, DamageType, Severity, Side

# Prompt versions: bump on ANY wording change of the matching ``prompts/*.md`` (also its first line); part of the
# LLM cache key.
SURVEY_PROMPT_VERSION = "l5-survey-v1"
DETECT_PROMPT_VERSION = "l5-detect-v1"  # original wording (kept for comparison); see DETECT_PROMPTS
DETECT_PROMPT_V2_VERSION = "l5-detect-v2"  # experiment l5-E1: recall-oriented wording
# prompt version -> prompt file (selected with Settings.l5_detect_prompt)
DETECT_PROMPT_DEFAULT = "l5-detect-v2"  # experiment l5-E1/E2 decision; must match Settings.l5_detect_prompt
DETECT_PROMPTS: dict[str, str] = {DETECT_PROMPT_VERSION: "detect", DETECT_PROMPT_V2_VERSION: "detect_v2"}
VERIFY_PROMPT_VERSION = "l5-verify-v1"
CONDITION_PROMPT_VERSION = "l5-condition-v3"  # plan A-l5-e3, E3b: lamps/mirrors/wheels comparative call

MAX_SURVEY_FRAMES = 24  # the survey sends ~16 thumbnails; headroom for a denser setting (guess)
MAX_DETECT_FRAMES = 8  # plan: batches of 4-8 consecutive frames (sweep constant)
MAX_VISIBLE_PARTS = 12  # per frame; 8 (plan) was hit in ~1/3 of real frames and rejected valid replies
MAX_DAMAGES_PER_FRAME = 6  # per frame, from the plan
MAX_IMAGE_PROBLEMS = 8  # one per FrameProblem member
MAX_CONDITIONS = 8  # one per Condition member
MAX_FRAME_NO = 9999  # frame labels are small indexes chosen by the orchestrator
MAX_CONDITION_IMAGES = (
    8  # plan E3b: 2 headlight + 2 mirror + 4 wheel images, ~1 detect call (MAX_DETECT_FRAMES)
)
MAX_CONDITION_JUDGEMENTS = 16  # plan E3b: one image can carry 2 hinted parts (mirror + wheel in a side view)
BBOX_LEN = 4  # [x, y, w, h], normalised to the frame

_PROMPT_PACKAGE = "rodi.damage"
_PROMPT_DIR = "prompts"


class ViewKind(StrEnum):
    FRONT = "front"
    REAR = "rear"
    SIDE = "side"
    FRONT_CORNER = "front_corner"
    REAR_CORNER = "rear_corner"
    WHEEL_CLOSEUP = "wheel_closeup"
    DETAIL = "detail"
    ROOF = "roof"
    INTERIOR = "interior"
    OTHER = "other"


class FrontOfCar(StrEnum):
    """Where the car's front points, in IMAGE space (never car left/right)."""

    IMAGE_LEFT = "image_left"
    IMAGE_RIGHT = "image_right"
    TOWARD_CAMERA = "toward_camera"
    AWAY_FROM_CAMERA = "away_from_camera"
    UNKNOWN = "unknown"


class FrameProblem(StrEnum):
    BLURRY = "blurry"
    GLARE = "glare"
    TOO_DARK = "too_dark"
    TOO_BRIGHT = "too_bright"
    OCCLUDED = "occluded"
    DIRTY_LENS = "dirty_lens"
    TOO_FAR = "too_far"
    NOT_A_CAR = "not_a_car"


class DamageDetail(StrEnum):
    """Where on the part (closed set so the Spanish detail text is a template, never model text)."""

    NONE = "none"
    CORNER = "corner"  # esquina
    LOWER = "lower"  # parte baja
    CENTRE = "centre"  # centro
    WHEEL_ARCH = "wheel_arch"  # paso de rueda
    NEAR_LIGHT = "near_light"  # junto al faro/piloto
    HANDLE = "handle"  # maneta


class LookalikeRisk(StrEnum):
    """What a mark could be instead of damage."""

    NONE = "none"
    REFLECTION = "reflection"
    WATER_DROPS = "water_drops"
    DIRT = "dirt"
    BODY_CREASE = "body_crease"
    DESIGN_LINE = "design_line"
    OTHER = "other"


class Condition(StrEnum):
    WET = "wet"
    DIRTY = "dirty"
    STRONG_REFLECTIONS = "strong_reflections"
    LOW_LIGHT = "low_light"
    OVEREXPOSED = "overexposed"
    CLUTTERED_BACKGROUND = "cluttered_background"
    OCCLUDING_OBJECTS = "occluding_objects"
    NONE = "none"


class PaintColour(StrEnum):
    WHITE = "white"
    BLACK = "black"
    GREY_SILVER = "grey_silver"
    BLUE = "blue"
    RED = "red"
    GREEN = "green"
    BROWN_BEIGE = "brown_beige"
    YELLOW_ORANGE = "yellow_orange"
    OTHER = "other"
    UNKNOWN = "unknown"


class WalkDirection(StrEnum):
    CLOCKWISE = "clockwise"
    COUNTER_CLOCKWISE = "counter_clockwise"
    UNKNOWN = "unknown"


class Verdict(StrEnum):
    DAMAGE = "damage"
    NOT_DAMAGE = "not_damage"
    UNSURE = "unsure"


class SurveyFrameRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame_no: int = Field(ge=0, le=MAX_FRAME_NO)
    view: ViewKind
    front_of_car: FrontOfCar


class SurveyRead(BaseModel):
    """Global look at the whole walk-around (thumbnails): orientation anchors, conditions, hero frame."""

    model_config = ConfigDict(extra="forbid")

    car_visible: bool
    frames: list[SurveyFrameRead] = Field(max_length=MAX_SURVEY_FRAMES)
    walk_direction: WalkDirection
    loop_complete: bool | None
    conditions: list[Condition] = Field(max_length=MAX_CONDITIONS)
    paint_colour: PaintColour
    hero_frame_no: int | None = Field(ge=0, le=MAX_FRAME_NO)


class DamageRead(BaseModel):
    """One suspected damage in one frame. ``bbox`` is [x, y, w, h] normalised to the frame (0-1)."""

    model_config = ConfigDict(extra="forbid")

    part: CarPart
    vehicle_side: Side | None  # the model's own opinion; only a second opinion for the geometric side
    detail: DamageDetail
    damage_type: DamageType
    bbox: list[float] = Field(min_length=BBOX_LEN, max_length=BBOX_LEN)
    confidence: float = Field(ge=0.0, le=1.0)
    lookalike_risk: LookalikeRisk
    severity: Severity

    def bbox_is_valid(self) -> bool:
        """True iff the box is finite, has positive size and lies inside the frame (0-1, small tolerance)."""
        return bbox_in_frame(self.bbox)


class FrameRead(BaseModel):
    model_config = ConfigDict(extra="forbid")

    frame_no: int = Field(ge=0, le=MAX_FRAME_NO)
    view: ViewKind
    front_of_car: FrontOfCar
    visible_parts: list[CarPart] = Field(max_length=MAX_VISIBLE_PARTS)
    image_problems: list[FrameProblem] = Field(max_length=MAX_IMAGE_PROBLEMS)
    damages: list[DamageRead] = Field(max_length=MAX_DAMAGES_PER_FRAME)


class DetectBatchRead(BaseModel):
    """Per-frame reads for a batch of consecutive frames."""

    model_config = ConfigDict(extra="forbid")

    frames: list[FrameRead] = Field(max_length=MAX_DETECT_FRAMES)

    def unexpected_frame_numbers(self, expected: Sequence[int]) -> list[int]:
        """Frame numbers the model returned that were not sent (the orchestrator drops those reads)."""
        allowed = set(expected)
        return [frame.frame_no for frame in self.frames if frame.frame_no not in allowed]


class VerifyRead(BaseModel):
    """Narrow second look at one candidate (box drawn + native crops)."""

    model_config = ConfigDict(extra="forbid")

    verdict: Verdict
    damage_type: DamageType | None
    lookalike: LookalikeRisk
    confidence: float = Field(ge=0.0, le=1.0)


class ConditionPart(StrEnum):
    """Parts the condition call judges (values equal the ``CarPart`` values)."""

    HEADLIGHT = CarPart.HEADLIGHT.value
    MIRROR = CarPart.MIRROR.value
    FRONT_WHEEL = CarPart.FRONT_WHEEL.value
    REAR_WHEEL = CarPart.REAR_WHEEL.value

    @property
    def car_part(self) -> CarPart:
        return CarPart(self.value)


# The defect type is fixed by the part, so the call cannot invent scratches.
# RODI vocabulary: opticas amarillentas, carcasas descoloridas, tapacubos.
CONDITION_DEFECT: Final[dict[ConditionPart, DamageType]] = {
    ConditionPart.HEADLIGHT: DamageType.FADED,
    ConditionPart.MIRROR: DamageType.FADED,
    ConditionPart.FRONT_WHEEL: DamageType.MISSING_PART,
    ConditionPart.REAR_WHEEL: DamageType.MISSING_PART,
}


class ConditionVerdict(StrEnum):
    DEFECT = "defect"
    OK = "ok"
    CANNOT_JUDGE = "cannot_judge"


class ConditionJudgement(BaseModel):
    """One judgement for one (image, hinted part). ``bbox`` is [x, y, w, h] normalised, required for ``defect``."""

    model_config = ConfigDict(extra="forbid")

    image_no: int = Field(ge=1, le=MAX_CONDITION_IMAGES)
    part: ConditionPart
    verdict: ConditionVerdict
    both_units_affected: (
        bool | None
    )  # headlight/mirror only: both units seen across the images and both defective
    bbox: list[float] | None = Field(min_length=BBOX_LEN, max_length=BBOX_LEN)
    confidence: float = Field(ge=0.0, le=1.0)
    lookalike_risk: LookalikeRisk


class ConditionRead(BaseModel):
    """Comparative look at lamps, mirrors and wheels across a few frames (one call per video)."""

    model_config = ConfigDict(extra="forbid")

    judgements: list[ConditionJudgement] = Field(max_length=MAX_CONDITION_JUDGEMENTS)


BBOX_TOLERANCE = 0.02  # models overshoot the frame edge by a pixel or two (guess)


def bbox_in_frame(bbox: Sequence[float]) -> bool:
    """Validate an [x, y, w, h] box in 0-1 frame coordinates (NaN/inf/zero-size/out-of-frame => False)."""
    if len(bbox) != BBOX_LEN:
        return False
    x, y, w, h = bbox
    values = (x, y, w, h)
    if any(v != v or v in (float("inf"), float("-inf")) for v in values):
        return False
    if w <= 0.0 or h <= 0.0 or x < -BBOX_TOLERANCE or y < -BBOX_TOLERANCE:
        return False
    return x + w <= 1.0 + BBOX_TOLERANCE and y + h <= 1.0 + BBOX_TOLERANCE


# ------------------------------------------------------------------------------------------------ prompts


class FrameLabel(NamedTuple):
    """An image sent to the model: its label index and its video timestamp."""

    frame_no: int
    t_s: float


def format_timestamp(t_s: float) -> str:
    """Seconds -> ``m:ss`` (negative or NaN clamp to 0:00)."""
    seconds = int(t_s) if t_s == t_s and t_s > 0 else 0
    return f"{seconds // 60}:{seconds % 60:02d}"


def load_prompt(name: str) -> str:
    """Return the stable prompt prefix ``prompts/<name>.md`` (packaged resource, cwd independent)."""
    resource = resources.files(_PROMPT_PACKAGE).joinpath(_PROMPT_DIR, f"{name}.md")
    return resource.read_text(encoding="utf-8")


def _frame_lines(frames: Sequence[FrameLabel]) -> str:
    return "\n".join(
        f"- image {position}: frame_no={label.frame_no}, time {format_timestamp(label.t_s)}"
        for position, label in enumerate(frames, start=1)
    )


def build_survey_prompt(frames: Sequence[FrameLabel]) -> str:
    """Stable survey prefix + the labelled thumbnail list (variable, last)."""
    return f"{load_prompt('survey')}\n{_frame_lines(frames)}\n"


def build_detect_prompt(
    frames: Sequence[FrameLabel],
    conditions: Sequence[Condition] = (),
    paint_colour: PaintColour = PaintColour.UNKNOWN,
    version: str = DETECT_PROMPT_VERSION,
) -> str:
    """Stable detect prefix (file chosen by ``version``, see ``DETECT_PROMPTS``) + survey context + frames (last)."""
    shown = ", ".join(c.value for c in conditions) or Condition.NONE.value
    context = f"Survey context: conditions = {shown}; paint colour = {paint_colour.value}.\n"
    return f"{load_prompt(DETECT_PROMPTS[version])}\n{context}{_frame_lines(frames)}\n"


class ConditionImage(NamedTuple):
    """An image of the condition call: its frame, timestamp, resolved view and the parts to judge in it."""

    frame_no: int
    t_s: float
    view: ViewKind
    parts: tuple[ConditionPart, ...]


def build_condition_prompt(
    images: Sequence[ConditionImage],
    conditions: Sequence[Condition] = (),
    paint_colour: PaintColour = PaintColour.UNKNOWN,
) -> str:
    """Stable condition prefix + survey context + one line per image with the parts to judge (variable, last)."""
    shown = ", ".join(c.value for c in conditions) or Condition.NONE.value
    context = f"Survey context: conditions = {shown}; paint colour = {paint_colour.value}.\n"
    lines = "\n".join(
        f"- image {position}: frame_no={img.frame_no}, time {format_timestamp(img.t_s)}, view={img.view.value}, "
        f"judge: {', '.join(p.value for p in img.parts)}"
        for position, img in enumerate(images, start=1)
    )
    return f"{load_prompt('condition')}\n{context}{lines}\n"


def build_verify_prompt(part: CarPart, damage_type: DamageType, frames: Sequence[FrameLabel]) -> str:
    """Stable verify prefix + the claim under test + labelled images (variable, last)."""
    claim = f"Claim to check: part = {part.value}; damage type = {damage_type.value}.\n"
    return f"{load_prompt('verify')}\n{claim}{_frame_lines(frames)}\n"


__all__ = [
    "BBOX_TOLERANCE",
    "CONDITION_DEFECT",
    "CONDITION_PROMPT_VERSION",
    "DETECT_PROMPTS",
    "DETECT_PROMPT_DEFAULT",
    "DETECT_PROMPT_V2_VERSION",
    "DETECT_PROMPT_VERSION",
    "MAX_CONDITION_IMAGES",
    "MAX_CONDITION_JUDGEMENTS",
    "SURVEY_PROMPT_VERSION",
    "VERIFY_PROMPT_VERSION",
    "Condition",
    "ConditionImage",
    "ConditionJudgement",
    "ConditionPart",
    "ConditionRead",
    "ConditionVerdict",
    "DamageDetail",
    "DamageRead",
    "DetectBatchRead",
    "FrameLabel",
    "FrameProblem",
    "FrameRead",
    "FrontOfCar",
    "LookalikeRisk",
    "PaintColour",
    "SurveyFrameRead",
    "SurveyRead",
    "Verdict",
    "VerifyRead",
    "ViewKind",
    "WalkDirection",
    "bbox_in_frame",
    "build_condition_prompt",
    "build_detect_prompt",
    "build_survey_prompt",
    "build_verify_prompt",
    "format_timestamp",
    "load_prompt",
]
