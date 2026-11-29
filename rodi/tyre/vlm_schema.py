"""Internal response schema and prompt loader for the vision-model sidewall read (Level 2).

Internal to ``rodi.tyre``: the public output stays ``TyreCodeResult`` from ``rodi.contracts``. Every string is
length-capped and there is deliberately no free-text field (an injection channel that nothing would parse).
"""

from __future__ import annotations

from enum import StrEnum
from importlib import resources

from pydantic import BaseModel, ConfigDict, Field

PROMPT_VERSION = "sidewall-v2"
"""Bump on ANY wording change of ``prompts/sidewall.md`` (also its first line); part of the LLM cache key."""

MAX_REGION_TEXT_CHARS = (
    80  # longest plausible size line "LT245/75R16 120/116S 10PR LOAD RANGE E" fits (guess)
)
MAX_MARKINGS = 12  # a sidewall rarely carries more than a handful of marks (guess)
MAX_IMAGE_PROBLEMS = 9  # one per ImageProblem member

_PROMPT_PACKAGE = "rodi.tyre"
_PROMPT_PATH = ("prompts", "sidewall.md")


class Legibility(StrEnum):
    CLEAR = "clear"
    PARTIAL = "partial"
    UNREADABLE = "unreadable"


class ImageProblem(StrEnum):
    BLURRY = "blurry"
    GLARE = "glare"
    TOO_DARK = "too_dark"
    TOO_BRIGHT = "too_bright"
    PARTIAL_VIEW = "partial_view"
    OCCLUDED = "occluded"
    DIRTY = "dirty"
    TOO_FAR = "too_far"
    NOT_A_TYRE = "not_a_tyre"


class TextRegion(BaseModel):
    """One transcribed piece of sidewall text, verbatim, with the model's own legibility estimate."""

    model_config = ConfigDict(extra="forbid")

    text: str | None = Field(max_length=MAX_REGION_TEXT_CHARS)
    legibility: Legibility
    confidence: float = Field(ge=0.0, le=1.0)


class SidewallRead(BaseModel):
    """What the vision model returns for the images of one photo."""

    model_config = ConfigDict(extra="forbid")

    sidewall_visible: bool
    image_problems: list[ImageProblem] = Field(max_length=MAX_IMAGE_PROBLEMS)
    size_line: TextRegion | None
    dot_line: TextRegion | None
    markings: list[TextRegion] = Field(max_length=MAX_MARKINGS)
    text_rotation_deg: int | None = Field(ge=-180, le=180)  # clockwise turn that makes the main text upright


def load_prompt() -> str:
    """Return the sidewall prompt text (packaged resource, independent of the working directory)."""
    resource = resources.files(_PROMPT_PACKAGE)
    for part in _PROMPT_PATH:
        resource = resource.joinpath(part)
    return resource.read_text(encoding="utf-8")
