"""L5 orchestrator tests: synthetic videos + a scripted fake vision model (no RODI data, no network)."""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, TypeVar

import pytest
from pydantic import BaseModel

import rodi.damage.walkaround as wk
from rodi.config import Settings
from rodi.contracts import (
    CarPart,
    DamageStatus,
    FlagCode,
    Side,
    Status,
    WalkaroundResult,
)
from rodi.damage.vlm_schema import DetectBatchRead, SurveyRead, VerifyRead
from rodi.errors import ExternalServiceError
from rodi.llm import ImageInput, ProviderRefusalError

T = TypeVar("T", bound=BaseModel)
VideoFactory = Callable[..., Path]
Handler = Callable[[str, int], dict[str, Any] | Exception]

_FRAME_NO = re.compile(r"frame_no=(\d+)")
_CLAIM_PART = re.compile(r"part = ([a-z_]+)")

SCUFF_FRAMES = {2, 3, 4}  # front door scuff seen in three consecutive frames
REFLECTION_FRAME = 8  # one low-confidence "scratch" on the rear door that verify rejects
CHIP_FRAME = 6  # one uncorroborated bonnet chip: verify unsure -> pending


@dataclass
class ScriptedLLM:
    """Fake ``VisionLLM`` that answers by schema; detect answers echo the frame numbers in the prompt."""

    survey: Handler
    detect: Handler
    verify: Handler
    calls: list[str] = field(default_factory=list)

    @property
    def model_id(self) -> str:
        return "fake-l5"

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        self.calls.append(schema.__name__)
        handler = {SurveyRead: self.survey, DetectBatchRead: self.detect, VerifyRead: self.verify}[schema]
        answer = handler(prompt, len(images))
        if isinstance(answer, Exception):
            raise answer
        return schema.model_validate(answer)


def _survey(_prompt: str, _n: int) -> dict[str, Any]:
    return {
        "car_visible": True,
        "frames": [],
        "walk_direction": "unknown",
        "loop_complete": None,
        "conditions": ["none"],
        "paint_colour": "blue",
        "hero_frame_no": None,
    }


def _damage(part: str, dtype: str, bbox: list[float], conf: float, look: str = "none") -> dict[str, Any]:
    return {
        "part": part,
        "vehicle_side": None,
        "detail": "none",
        "damage_type": dtype,
        "bbox": bbox,
        "confidence": conf,
        "lookalike_risk": look,
        "severity": "minor",
    }


def _frame(frame_no: int) -> dict[str, Any]:
    damages: list[dict[str, Any]] = []
    if frame_no in SCUFF_FRAMES:
        damages.append(_damage("front_door", "scuff", [0.40, 0.50, 0.10, 0.08], 0.9))
    if frame_no == REFLECTION_FRAME:
        damages.append(_damage("rear_door", "scratch", [0.30, 0.40, 0.20, 0.05], 0.45, "reflection"))
    if frame_no == CHIP_FRAME:
        damages.append(_damage("bonnet", "chip", [0.50, 0.20, 0.04, 0.04], 0.6))
    return {
        "frame_no": frame_no,
        "view": "side",
        "front_of_car": "image_right",  # observer at the right flank: car's front to image-right
        "visible_parts": ["front_door", "rear_door", "bonnet"],
        "image_problems": [],
        "damages": damages,
    }


def _detect(prompt: str, _n: int) -> dict[str, Any]:
    return {"frames": [_frame(int(n)) for n in _FRAME_NO.findall(prompt)]}


def _verify(prompt: str, _n: int) -> dict[str, Any]:
    part = _CLAIM_PART.search(prompt)
    claim = part.group(1) if part else ""
    verdict, conf = {"front_door": ("damage", 0.9), "rear_door": ("not_damage", 0.9)}.get(
        claim, ("unsure", 0.5)
    )
    return {"verdict": verdict, "damage_type": None, "lookalike": "none", "confidence": conf}


def _client(**overrides: Handler) -> ScriptedLLM:
    handlers: dict[str, Handler] = {"survey": _survey, "detect": _detect, "verify": _verify, **overrides}
    return ScriptedLLM(**handlers)


@pytest.fixture
def out_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "outputs"
    settings = Settings(_env_file=None, output_dir=out)  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    return out


@pytest.fixture
def video(make_video: VideoFactory) -> Path:
    return make_video(duration_s=12.0, fps=10, name="car.mp4")


def _run(video: Path, client: ScriptedLLM) -> WalkaroundResult:
    return wk.analyse_video(video, element_id="car", client=client, workers=1)


def test_happy_path_confirms_corroborated_damage_and_keeps_doubt_pending(video: Path, out_dir: Path) -> None:
    result = _run(video, _client())
    WalkaroundResult.model_validate(result.model_dump())  # contract-valid round trip
    assert result.status is Status.OK
    by_part = {d.zone.part: d for d in result.damages}
    scuff = by_part[CarPart.FRONT_DOOR]
    assert scuff.status is DamageStatus.CONFIRMED
    assert scuff.zone.side is Side.RIGHT
    assert by_part[CarPart.BONNET].status is DamageStatus.PENDING_VERIFICATION
    assert by_part[CarPart.BONNET].description_es.startswith("Posible")
    assert result.needs_verification  # a pending item exists
    for item in result.damages:
        assert item.evidence, "every reported damage has a photo"
        for ev in item.evidence:
            assert (out_dir / ev.frame_ref).is_file()
            assert ev.crop_ref is not None and (out_dir / ev.crop_ref).is_file()


def test_reflection_rejected_by_verification_is_not_reported(video: Path, out_dir: Path) -> None:
    result = _run(video, _client())
    assert CarPart.REAR_DOOR not in {d.zone.part for d in result.damages}


def test_rejected_zone_is_never_listed_as_clean(video: Path, out_dir: Path) -> None:
    result = _run(video, _client())
    assert all(z.part is not CarPart.REAR_DOOR for z in result.clean_zones)


def test_unverified_damage_is_never_confirmed(video: Path, out_dir: Path) -> None:
    result = _run(video, _client(verify=lambda _p, _n: ExternalServiceError("down")))
    assert result.damages
    assert all(d.status is DamageStatus.PENDING_VERIFICATION for d in result.damages)
    assert result.status is Status.LOW_CONFIDENCE
    assert any(f.code is FlagCode.LLM_FAILED for f in result.flags)


def test_all_detect_calls_failing_is_an_error_with_llm_failed(video: Path, out_dir: Path) -> None:
    result = _run(video, _client(detect=lambda _p, _n: ExternalServiceError("503")))
    assert result.status is Status.ERROR
    assert result.reason
    assert any(f.code is FlagCode.LLM_FAILED for f in result.flags)
    assert result.damages == []


def test_all_detect_calls_refused_is_an_error_with_llm_refused(video: Path, out_dir: Path) -> None:
    result = _run(video, _client(detect=lambda _p, _n: ProviderRefusalError("safety")))
    assert result.status is Status.ERROR
    assert any(f.code is FlagCode.LLM_REFUSED for f in result.flags)


def test_some_detect_calls_failing_gives_low_confidence(video: Path, out_dir: Path) -> None:
    def flaky(prompt: str, n: int) -> dict[str, Any] | Exception:
        frames = [int(x) for x in _FRAME_NO.findall(prompt)]
        return ExternalServiceError("503") if min(frames) > 5 else _detect(prompt, n)

    result = _run(video, _client(detect=flaky))
    full = _run(video, _client())
    assert result.status is Status.LOW_CONFIDENCE
    assert result.needs_verification
    assert result.reason and "detection calls failed" in result.reason
    assert result.confidence < full.confidence


def test_survey_failure_is_not_fatal(video: Path, out_dir: Path) -> None:
    result = _run(video, _client(survey=lambda _p, _n: ExternalServiceError("503")))
    assert result.status is Status.LOW_CONFIDENCE
    assert result.damages


def test_invalid_boxes_and_unexpected_frames_are_ignored_with_a_flag(video: Path, out_dir: Path) -> None:
    def sloppy(prompt: str, n: int) -> dict[str, Any]:
        answer = _detect(prompt, n)
        answer["frames"][0]["damages"].append(_damage("roof", "dent", [0.9, 0.9, 0.5, 0.5], 0.9))
        answer["frames"].append(_frame(999))
        return answer

    result = _run(video, _client(detect=sloppy))
    assert result.status is Status.OK
    assert CarPart.ROOF not in {d.zone.part for d in result.damages}
    assert any(f.code is FlagCode.OTHER and "invalid boxes" in (f.message or "") for f in result.flags)


@pytest.mark.parametrize("content", [b"", b"not a video at all" * 100])
def test_unusable_video_is_unmeasurable_without_any_model_call(
    tmp_path: Path, out_dir: Path, content: bytes
) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(content)
    client = _client()
    result = _run(bad, client)
    assert result.status is Status.UNMEASURABLE
    assert result.reason
    assert client.calls == []


def test_too_short_video_is_unmeasurable(make_video: VideoFactory, out_dir: Path) -> None:
    client = _client()
    result = _run(make_video(duration_s=2.0, name="short.mp4"), client)
    assert result.status is Status.UNMEASURABLE
    assert client.calls == []


def test_unavailable_client_is_an_error_not_a_crash(
    video: Path, out_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def boom() -> None:
        raise ExternalServiceError("no API key configured")

    monkeypatch.setattr(wk, "default_client", boom)
    result = wk.analyse_walkaround(video, element_id="car")
    assert result.status is Status.ERROR
    assert any(f.code is FlagCode.LLM_FAILED for f in result.flags)


def test_unexpected_exception_becomes_error_result(
    video: Path, out_dir: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def explode(*_a: object, **_k: object) -> None:
        raise RuntimeError("bug")

    monkeypatch.setattr(wk, "cluster", explode)
    result = _run(video, _client())
    assert result.status is Status.ERROR
    assert result.reason == "internal error: RuntimeError"


def test_calls_stay_within_the_hard_cap(make_video: VideoFactory, out_dir: Path) -> None:
    client = _client()
    result = _run(make_video(duration_s=40.0, fps=5, name="long.mp4"), client)
    assert len(client.calls) <= wk.MAX_CALLS_PER_VIDEO
    assert result.meta.extra["llm_calls"] == len(client.calls)
    assert client.calls.count("SurveyRead") == 1


@pytest.mark.parametrize("n_frames", [1, 6, 7, 30, 81, 200])
def test_batch_plan_covers_every_frame_within_the_call_cap(n_frames: int) -> None:
    plan = wk.plan_batches(n_frames)
    assert len(plan.batches) <= wk.MAX_DETECT_CALLS
    covered = {i for batch in plan.batches for i in batch}
    assert len(covered) + plan.skipped_frames == n_frames
    if n_frames <= 81:
        assert plan.skipped_frames == 0


def test_two_runs_give_identical_json_except_timing(video: Path, out_dir: Path) -> None:
    def dump(result: WalkaroundResult) -> str:
        data = result.model_dump(mode="json")
        data["meta"].pop("elapsed_s")
        return json.dumps(data, sort_keys=True)

    assert dump(_run(video, _client())) == dump(_run(video, _client()))


def test_parallel_and_sequential_runs_agree(video: Path, out_dir: Path) -> None:
    sequential = _run(video, _client())
    parallel = wk.analyse_video(video, element_id="car", client=_client(), workers=4)
    assert [d.model_dump() for d in sequential.damages] == [d.model_dump() for d in parallel.damages]


def test_meta_records_method_model_and_call_counts(video: Path, out_dir: Path) -> None:
    result = _run(video, _client())
    assert result.meta.method == wk.METHOD
    assert result.meta.model == "fake-l5"
    assert result.meta.input_sha256 and len(result.meta.input_sha256[0]) == 64
    extra = result.meta.extra
    assert extra["detect_calls"] == len(wk.plan_batches(result.video.frames_analysed).batches)  # type: ignore[union-attr]
    assert extra["fallback_used"] is False
    assert result.hero_frame is not None and (out_dir / result.hero_frame.frame_ref).is_file()


def test_registry_serves_the_real_engine() -> None:
    from rodi.services import get_services

    services = get_services(use_mocks=False)
    assert "analyse_walkaround" not in services.mocked


@pytest.mark.parametrize(
    ("configured", "expected"), [("l5-detect-v1", "l5-detect-v1"), ("nope", "l5-detect-v2")]
)
def test_detect_prompt_version_comes_from_settings(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, configured: str, expected: str
) -> None:
    settings = Settings(_env_file=None, output_dir=tmp_path / "o", l5_detect_prompt=configured)  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    versions: list[str] = []
    client = _client()
    original = client.generate_structured

    def spy(**kw: Any) -> Any:
        if kw["schema"] is DetectBatchRead:
            versions.append(kw["prompt_version"])
        return original(**kw)

    monkeypatch.setattr(client, "generate_structured", spy)
    result = _run(video, client)
    assert set(versions) == {expected}
    assert f"detect={expected}" in (result.meta.prompt_version or "")


@pytest.mark.parametrize(("mode", "rear_door_kept"), [("veto", False), ("promote_only", True)])
def test_verify_mode_decides_whether_a_rejection_deletes_the_item(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, mode: str, rear_door_kept: bool
) -> None:
    settings = Settings(_env_file=None, output_dir=tmp_path / "o", l5_verify_mode=mode)  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)

    def reject_rear_door(prompt: str, n: int) -> dict[str, Any]:
        answer = _verify(prompt, n)
        if "part = rear_door" in prompt:
            answer.update(verdict="not_damage", confidence=0.9)
        return answer

    def sure_rear_door(prompt: str, n: int) -> dict[str, Any]:  # 3 agreeing frames, so the score survives
        answer = _detect(prompt, n)
        for frame in answer["frames"]:
            if frame["frame_no"] in SCUFF_FRAMES:
                frame["damages"].append(_damage("rear_door", "scratch", [0.10, 0.40, 0.10, 0.05], 0.7))
        return answer

    result = _run(video, _client(detect=sure_rear_door, verify=reject_rear_door))
    rear = [d for d in result.damages if d.zone.part is CarPart.REAR_DOOR]
    assert bool(rear) is rear_door_kept
    if rear:
        assert rear[0].status is DamageStatus.PENDING_VERIFICATION  # a rejected item is never confirmed
    scuff = next(d for d in result.damages if d.zone.part is CarPart.FRONT_DOOR)
    assert scuff.status is DamageStatus.CONFIRMED  # positive verification still confirms in both modes
    assert result.meta.extra["verify_mode"] == mode
