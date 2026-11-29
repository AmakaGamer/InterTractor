"""Coarse-to-fine damage location (rodi/damage/refine.py, D-041): rules, mapping and the engine hook.

Synthetic frames and a scripted fake model only (no RODI data, no network).
"""

from __future__ import annotations

import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import cv2
import numpy as np
import pytest
from pydantic import BaseModel

import rodi.damage.walkaround as wk
from rodi.config import Settings
from rodi.contracts import BBox, CarPart, DamageType, Side, WalkaroundResult
from rodi.damage.frames import SelectedFrame
from rodi.damage.refine import (
    REFINE_PROMPT_VERSION,
    RefineOutcome,
    RefineRead,
    interpret,
    refine_location,
    zoom_window,
)
from rodi.damage.vlm_schema import DetectBatchRead, SurveyRead, VerifyRead, load_prompt
from rodi.errors import ExternalServiceError
from rodi.llm import ImageInput

T = TypeVar("T", bound=BaseModel)
VideoFactory = Callable[..., Path]

W, H = 720, 1280  # portrait phone frame


def _frame(width_px: int = W, height_px: int = H) -> SelectedFrame:
    img = np.full((height_px, width_px, 3), 200, np.uint8)
    ok, jpg = cv2.imencode(".jpg", img)
    assert ok
    return SelectedFrame(0, 1.0, 100.0, 1.0, 0, jpg.tobytes(), width_px, height_px)


ROUGH = BBox(x=0.40, y=0.60, w=0.10, h=0.05)


# ------------------------------------------------------------------------------------------------ zoom window


def test_zoom_window_is_centred_on_the_rough_box_and_at_least_55_percent_of_the_short_side() -> None:
    x0, y0, side = zoom_window(ROUGH, W, H)
    assert side == round(0.55 * W)
    assert abs((x0 + side / 2) - 0.45 * W) <= 1
    assert abs((y0 + side / 2) - 0.625 * H) <= 1


def test_zoom_window_is_clamped_inside_the_frame_near_an_edge() -> None:
    x0, y0, side = zoom_window(BBox(x=0.0, y=0.95, w=0.05, h=0.05), W, H)
    assert x0 == 0
    assert y0 + side == H


def test_zoom_window_never_exceeds_the_short_side_for_a_huge_box() -> None:
    _, _, side = zoom_window(BBox(x=0.0, y=0.0, w=1.0, h=1.0), W, H)
    assert side == W


# ------------------------------------------------------------------------------------------------ rules


def test_box_inside_the_zoom_is_mapped_back_to_the_frame() -> None:
    window = (100, 600, 400)
    outcome, box = interpret(RefineRead(visible=True, box_2d=[250, 500, 500, 750]), window, W, H)
    assert outcome is RefineOutcome.REFINED
    assert box is not None
    assert box.x == pytest.approx((100 + 0.5 * 400) / W)
    assert box.y == pytest.approx((600 + 0.25 * 400) / H)
    assert box.w == pytest.approx(0.25 * 400 / W)
    assert box.h == pytest.approx(0.25 * 400 / H)


def test_unsure_answer_still_gives_its_best_guess_box() -> None:
    outcome, box = interpret(RefineRead(visible=False, box_2d=[250, 500, 500, 750]), (100, 600, 400), W, H)
    assert outcome is RefineOutcome.NOT_FOUND
    assert box is not None and box.x == pytest.approx((100 + 0.5 * 400) / W)


def test_unsure_answer_with_an_empty_box_is_a_failed_answer() -> None:
    outcome, box = interpret(RefineRead(visible=False, box_2d=[0, 0, 0, 0]), (0, 0, 400), W, H)
    assert (outcome, box) == (RefineOutcome.FAILED, None)


def test_box_over_half_the_zoom_is_vague_but_still_used() -> None:
    outcome, box = interpret(RefineRead(visible=True, box_2d=[0, 0, 900, 900]), (0, 0, 400), W, H)
    assert outcome is RefineOutcome.VAGUE
    assert box is not None and box.w == pytest.approx(0.9 * 400 / W)


@pytest.mark.parametrize("box_2d", [[500, 500, 500, 600], [600, 500, 400, 700], [500, 500, 503, 503]])
def test_degenerate_or_inverted_box_is_a_failed_answer(box_2d: list[int]) -> None:
    outcome, _ = interpret(RefineRead(visible=True, box_2d=box_2d), (0, 0, 400), W, H)
    assert outcome is RefineOutcome.FAILED


def test_out_of_range_coordinates_are_clamped_to_the_zoom() -> None:
    outcome, box = interpret(RefineRead(visible=True, box_2d=[-50, 900, 300, 1400]), (0, 0, 400), W, H)
    assert outcome is RefineOutcome.REFINED
    assert box is not None and box.x + box.w <= 1.0


# ------------------------------------------------------------------------------------------------ one call


def test_failed_call_keeps_the_rough_box() -> None:
    result = refine_location(
        _frame(), ROUGH, CarPart.REAR_BUMPER, Side.LEFT, DamageType.DENT, lambda _p, _j: None
    )
    assert result.outcome is RefineOutcome.FAILED
    assert result.bbox == ROUGH


def test_the_model_gets_one_zoomed_jpeg_and_the_claim() -> None:
    seen: dict[str, Any] = {}

    def ask(prompt: str, jpeg: bytes) -> RefineRead:
        seen["prompt"], seen["jpeg"] = prompt, jpeg
        return RefineRead(visible=True, box_2d=[400, 400, 600, 600])

    result = refine_location(_frame(), ROUGH, CarPart.REAR_BUMPER, Side.LEFT, DamageType.DENT, ask)
    assert result.outcome is RefineOutcome.REFINED
    assert "dent on the rear bumper, left side of the car" in seen["prompt"]
    img = cv2.imdecode(np.frombuffer(seen["jpeg"], np.uint8), cv2.IMREAD_COLOR)
    assert img is not None and img.shape[0] == img.shape[1]  # the square zoom, not the whole frame


def test_refine_prompt_carries_its_version_header() -> None:
    assert load_prompt("refine").startswith(f"<!-- PROMPT_VERSION: {REFINE_PROMPT_VERSION} -->")


# ------------------------------------------------------------------------------------------------ engine hook

_FRAME_NO = re.compile(r"frame_no=(\d+)")
SCUFF_FRAMES = {2, 3, 4}


@dataclass
class _Scripted:
    """Fake VisionLLM: one confirmed front-door scuff; ``refine`` decides the zoom answer."""

    refine: Callable[[], dict[str, Any] | Exception]
    calls: list[str] = field(default_factory=list)

    @property
    def model_id(self) -> str:
        return "fake-l5"

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        self.calls.append(schema.__name__)
        answer: dict[str, Any] | Exception
        if schema is SurveyRead:
            answer = {
                "car_visible": True,
                "frames": [],
                "walk_direction": "unknown",
                "loop_complete": None,
                "conditions": ["none"],
                "paint_colour": "blue",
                "hero_frame_no": None,
            }
        elif schema is DetectBatchRead:
            answer = {"frames": [_detect_frame(int(n)) for n in _FRAME_NO.findall(prompt)]}
        elif schema is VerifyRead:
            answer = {"verdict": "damage", "damage_type": None, "lookalike": "none", "confidence": 0.9}
        elif schema is RefineRead:
            assert len(images) == 1 and prompt_version == REFINE_PROMPT_VERSION
            answer = self.refine()
        else:
            raise AssertionError(f"unexpected {schema.__name__} call")
        if isinstance(answer, Exception):
            raise answer
        return schema.model_validate(answer)


def _detect_frame(frame_no: int) -> dict[str, Any]:
    damages = []
    if frame_no in SCUFF_FRAMES:
        damages.append(
            {
                "part": "front_door",
                "vehicle_side": None,
                "detail": "none",
                "damage_type": "scuff",
                "bbox": [0.40, 0.50, 0.10, 0.08],
                "confidence": 0.9,
                "lookalike_risk": "none",
                "severity": "minor",
            }
        )
    return {
        "frame_no": frame_no,
        "view": "side",
        "front_of_car": "image_right",
        "visible_parts": ["front_door"],
        "image_problems": [],
        "damages": damages,
    }


def _run(
    make_video: VideoFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, client: _Scripted, *, on: bool
) -> WalkaroundResult:
    settings = Settings(_env_file=None, output_dir=tmp_path / "out", l5_refine_boxes=on)  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    video = make_video(duration_s=12.0, fps=10, name="car.mp4")
    return wk.analyse_video(video, element_id="car", client=client, workers=1)


def _scuff(result: WalkaroundResult) -> Any:
    return next(d for d in result.damages if d.zone.part is CarPart.FRONT_DOOR)


def test_refined_box_replaces_the_detect_box_and_is_recorded(
    make_video: VideoFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _Scripted(refine=lambda: {"visible": True, "box_2d": [100, 100, 300, 300]})
    result = _run(make_video, tmp_path, monkeypatch, client, on=True)
    best = _scuff(result).evidence[0]
    assert best.bbox is not None and best.bbox != BBox(x=0.40, y=0.50, w=0.10, h=0.08)
    assert best.crop_ref is not None
    assert result.meta.extra["refine_refined"] >= 1
    assert f"refine={REFINE_PROMPT_VERSION}" in (result.meta.prompt_version or "")


@pytest.mark.parametrize(
    ("answer", "counter"),
    [
        ({"visible": False, "box_2d": [100, 100, 300, 300]}, "refine_not_found"),
        ({"visible": True, "box_2d": [0, 0, 950, 950]}, "refine_vague"),
        ({"visible": False, "box_2d": [0, 0, 0, 0]}, "refine_failed"),
    ],
)
def test_every_damage_keeps_a_circle_whatever_the_zoom_answer(
    make_video: VideoFactory,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    answer: dict[str, Any],
    counter: str,
) -> None:
    client = _Scripted(refine=lambda: answer)
    result = _run(make_video, tmp_path, monkeypatch, client, on=True)
    assert result.damages
    for item in result.damages:
        assert item.evidence and all(ev.bbox is not None and ev.crop_ref is not None for ev in item.evidence)
    assert result.meta.extra[counter] >= 1


def test_refine_call_failure_keeps_the_detect_box_and_the_result_ok(
    make_video: VideoFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _Scripted(refine=lambda: ExternalServiceError("503"))
    result = _run(make_video, tmp_path, monkeypatch, client, on=True)
    best = _scuff(result).evidence[0]
    assert best.bbox is not None
    assert (best.bbox.x, best.bbox.y, best.bbox.w, best.bbox.h) == pytest.approx((0.40, 0.50, 0.10, 0.08))
    assert result.meta.extra["refine_failed"] >= 1


def test_setting_off_makes_no_refine_call(
    make_video: VideoFactory, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _Scripted(refine=lambda: AssertionError("must not be called"))
    result = _run(make_video, tmp_path, monkeypatch, client, on=False)
    assert "RefineRead" not in client.calls
    assert "refine_refined" not in result.meta.extra
    assert result.damages
