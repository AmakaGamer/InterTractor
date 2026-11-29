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
from rodi.damage.vlm_schema import ConditionRead, DetectBatchRead, SurveyRead, VerifyRead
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
    condition: Handler | None = None
    calls: list[str] = field(default_factory=list)

    @property
    def model_id(self) -> str:
        return "fake-l5"

    def generate_structured(
        self, *, prompt: str, images: Sequence[ImageInput], schema: type[T], prompt_version: str
    ) -> T:
        self.calls.append(schema.__name__)
        handlers: dict[type[BaseModel], Handler | None] = {
            SurveyRead: self.survey,
            DetectBatchRead: self.detect,
            VerifyRead: self.verify,
            ConditionRead: self.condition,
        }
        handler = handlers[schema]
        assert handler is not None, f"unexpected {schema.__name__} call"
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
    settings = Settings(_env_file=None, output_dir=out, l5_condition_check=False, l5_refine_boxes=False)  # type: ignore[call-arg]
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
    settings = Settings(
        _env_file=None, output_dir=tmp_path / "o", l5_detect_prompt=configured, l5_refine_boxes=False
    )  # type: ignore[call-arg]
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
    settings = Settings(_env_file=None, output_dir=tmp_path / "o", l5_verify_mode=mode, l5_refine_boxes=False)  # type: ignore[call-arg]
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


# ------------------------------------------------------------------------------------------------ E3b condition

_JUDGE_LINE = re.compile(r"- image (\d+): .*judge: ([a-z_, ]+)")


@pytest.fixture
def cond_dir(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    out = tmp_path / "outputs"
    settings = Settings(_env_file=None, output_dir=out, l5_condition_check=True, l5_refine_boxes=False)  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    return out


def _front_detect(prompt: str, _n: int) -> dict[str, Any]:
    """Every frame is a front view showing both headlights, no detect damage."""
    frames = [
        {
            "frame_no": int(n),
            "view": "front",
            "front_of_car": "toward_camera",
            "visible_parts": ["headlight", "front_bumper"],
            "image_problems": [],
            "damages": [],
        }
        for n in _FRAME_NO.findall(prompt)
    ]
    return {"frames": frames}


def _judgement(image_no: int, part: str, verdict: str, **over: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "image_no": image_no,
        "part": part,
        "verdict": verdict,
        "both_units_affected": None,
        "bbox": None,
        "confidence": 0.8,
        "lookalike_risk": "none",
    }
    if verdict == "defect":
        base.update(both_units_affected=True, bbox=[0.15, 0.40, 0.70, 0.18])
    return {**base, **over}


def _condition(*judgements: dict[str, Any]) -> Handler:
    return lambda _p, _n: {"judgements": list(judgements)}


def _cond_client(condition: Handler) -> ScriptedLLM:
    return _client(detect=_front_detect, condition=condition)


def test_both_lamps_faded_gives_one_pending_both_item_and_no_verify_call(video: Path, cond_dir: Path) -> None:
    client = _cond_client(_condition(_judgement(1, "headlight", "defect")))
    result = _run(video, client)
    items = [d for d in result.damages if d.zone.part is CarPart.HEADLIGHT]
    assert [(i.zone.side, i.status) for i in items] == [(Side.BOTH, DamageStatus.PENDING_VERIFICATION)]
    assert items[0].evidence
    assert client.calls.count("ConditionRead") == 1
    assert "VerifyRead" not in client.calls  # a condition-only item is never sent to verify
    assert result.meta.extra["condition_calls"] == 1
    assert result.meta.extra["condition_verdicts"] == "headlight:defect=1"
    assert (
        result.meta.prompt_version is not None and "condition=l5-condition-v3" in result.meta.prompt_version
    )


def test_ok_and_cannot_judge_make_no_item(video: Path, cond_dir: Path) -> None:
    client = _cond_client(_condition(_judgement(1, "headlight", "ok")))
    assert _run(video, client).damages == []
    client = _cond_client(_condition(_judgement(1, "headlight", "cannot_judge")))
    assert _run(video, client).damages == []


def test_unusable_judgements_are_ignored_and_counted(video: Path, cond_dir: Path) -> None:
    client = _cond_client(
        _condition(
            _judgement(1, "headlight", "defect", bbox=None),  # defect without a box
            _judgement(1, "mirror", "defect"),  # part not hinted for this image
            _judgement(5, "headlight", "defect"),  # image never sent
            _judgement(1, "headlight", "defect", confidence=0.55),  # below CONDITION_MIN_CONF
        )
    )
    result = _run(video, client)
    assert result.damages == []
    assert result.meta.extra["condition_ignored"] == 4
    assert any(f.code is FlagCode.OTHER and "condition judgements" in (f.message or "") for f in result.flags)


def test_duplicate_image_part_pair_first_judgement_wins(video: Path, cond_dir: Path) -> None:
    client = _cond_client(_condition(_judgement(1, "headlight", "ok"), _judgement(1, "headlight", "defect")))
    result = _run(video, client)
    assert result.damages == [] and result.meta.extra["condition_ignored"] == 1


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (ProviderRefusalError("no"), FlagCode.LLM_REFUSED),
        (ExternalServiceError("503"), FlagCode.LLM_FAILED),
        ({"judgements": "not a list"}, FlagCode.LLM_FAILED),
    ],
)
def test_condition_call_failure_is_typed_and_leaves_detect_items_alone(
    video: Path, cond_dir: Path, error: Exception | dict[str, Any], code: FlagCode
) -> None:
    result = _run(video, _cond_client(lambda _p, _n: error))
    assert result.status is Status.LOW_CONFIDENCE
    assert any(f.code is code for f in result.flags)
    assert result.reason is not None and "condition check failed" in result.reason
    assert result.damages == []


def test_flag_off_makes_no_condition_call_and_keeps_the_old_cap(video: Path, out_dir: Path) -> None:
    client = _client(detect=_front_detect)  # no condition handler: a call would fail the assertion
    result = _run(video, client)
    assert "ConditionRead" not in client.calls
    assert "condition_calls" not in result.meta.extra
    assert result.meta.prompt_version is not None and "condition" not in result.meta.prompt_version


def test_no_eligible_frames_means_no_condition_call(video: Path, cond_dir: Path) -> None:
    client = _client(condition=_condition())  # the default detect reads show doors/bonnet only
    result = _run(video, client)
    assert "ConditionRead" not in client.calls
    assert result.meta.extra["condition_calls"] == 0


def test_cap_is_28_with_the_flag_and_27_without() -> None:
    assert wk.MAX_CALLS_PER_VIDEO == 1 + 16 + 1 + 10
    budget = wk._Budget(wk.MAX_CALLS_PER_VIDEO)
    for _ in range(wk.MAX_CALLS_PER_VIDEO):
        budget.take()
    with pytest.raises(wk.CallBudgetExceeded):
        budget.take()


# picking (pure)


def _sel(index: int, t_s: float, *, rel: float = 1.0, jpeg: bytes = b"x") -> Any:
    from rodi.damage.frames import SelectedFrame

    return SelectedFrame(index, t_s, 100.0, rel, 0, jpeg, 10, 10)


def _fr(i: int, parts: list[str], view: str = "front", problems: list[str] | None = None) -> Any:
    from rodi.damage.vlm_schema import FrameRead

    return FrameRead.model_validate(
        {
            "frame_no": i,
            "view": view,
            "front_of_car": "unknown",
            "visible_parts": parts,
            "image_problems": problems or [],
            "damages": [],
        }
    )


def _rv(i: int, t_s: float, view: str) -> Any:
    from rodi.damage.orientation import ResolvedView
    from rodi.damage.vlm_schema import ViewKind

    return ResolvedView(t_s, i, ViewKind(view), None, 0.0)


def _scene_inputs(spec: dict[int, tuple[list[str], str]]) -> tuple[dict[int, Any], dict[int, Any], list[Any]]:
    reads = {i: _fr(i, parts, view) for i, (parts, view) in spec.items()}
    views = {i: _rv(i, float(i), view) for i, (_, view) in spec.items()}
    frames = [_sel(i, float(i)) for i in range(max(spec) + 1)]
    return reads, views, frames


def test_picking_prefers_front_view_for_headlights() -> None:
    spec = {i: (["headlight"], "front_corner") for i in range(0, 4)}
    spec |= {i: (["headlight"], "front") for i in range(10, 13)}
    reads, views, frames = _scene_inputs(spec)
    picked = wk.pick_condition_images(reads, views, frames)
    assert [(p.frame_no, p.view.value) for p in picked] == [
        (1, "front_corner"),
        (11, "front"),
    ]  # tie at the median: lower index
    assert all(p.parts == (wk.ConditionPart.HEADLIGHT,) for p in picked)


def test_picking_takes_one_frame_per_mirror_pass_near_the_run_median() -> None:
    spec = {i: (["mirror"], "side") for i in [*range(7, 19), *range(42, 53)]}
    reads, views, frames = _scene_inputs(spec)
    picked = wk.pick_condition_images(reads, views, frames)
    assert [p.frame_no for p in picked] == [12, 47]


def test_picking_never_exceeds_the_image_cap_and_merges_parts_of_one_frame() -> None:
    spec = {i: (["headlight", "mirror", "front_wheel", "rear_wheel"], "side") for i in range(0, 60, 10)}
    spec |= {i + 1: (["headlight"], "front") for i in range(100, 160, 10)}
    reads, views, frames = _scene_inputs(spec)
    picked = wk.pick_condition_images(reads, views, frames)
    assert 0 < len(picked) <= wk.MAX_CONDITION_IMAGES
    assert [p.frame_no for p in picked] == sorted(p.frame_no for p in picked)
    assert any(len(p.parts) > 1 for p in picked)


def test_picking_is_deterministic_under_dict_order() -> None:
    spec = {i: (["mirror", "front_wheel"], "side") for i in [*range(3, 9), *range(30, 36)]}
    reads, views, frames = _scene_inputs(spec)
    shuffled_reads = dict(reversed(list(reads.items())))
    shuffled_views = dict(reversed(list(views.items())))
    assert wk.pick_condition_images(reads, views, frames) == wk.pick_condition_images(
        shuffled_reads, shuffled_views, frames
    )


def test_picking_skips_not_a_car_unsharp_and_empty_frames() -> None:
    spec = {i: (["headlight"], "front") for i in range(4)}
    reads, views, frames = _scene_inputs(spec)
    reads[0] = _fr(0, ["headlight"], "front", ["not_a_car"])
    frames[1] = _sel(1, 1.0, rel=0.2)
    frames[2] = _sel(2, 2.0, jpeg=b"")
    assert [p.frame_no for p in wk.pick_condition_images(reads, views, frames)] == [3]


def test_picking_prefers_the_frame_with_fewer_reported_problems_within_a_pass() -> None:
    spec = {i: (["headlight"], "front") for i in range(5)}
    reads, views, frames = _scene_inputs(spec)
    for i in (0, 1, 2, 3):
        reads[i] = _fr(i, ["headlight"], "front", ["too_dark", "blurry"])
    reads[4] = _fr(4, ["headlight"], "front", ["too_dark"])
    assert [p.frame_no for p in wk.pick_condition_images(reads, views, frames)] == [4]


def test_batch_wide_dark_and_glare_flags_still_give_one_pick_per_pass() -> None:
    """Regression: detect reads repeat too_dark/glare/blurry on every frame of a dim garage walk-around.

    As hard filters they emptied the pick (no condition call at all); they may only rank frames inside a pass.
    """
    side_a = ["rear_door", "front_door", "side_window", "mirror", "sill", "front_wheel", "pillar"]
    front = ["bonnet", "front_bumper", "headlight", "grille", "windscreen", "front_wing"]
    side_b = ["front_wing", "front_door", "mirror", "windscreen", "front_wheel", "rear_wheel", "sill"]
    dim = ["glare", "too_dark"]
    spec: dict[int, tuple[list[str], str, list[str]]] = {}
    spec |= {i: (side_a, "side", [*dim, "blurry"] if i < 3 else dim) for i in range(0, 8)}
    spec |= dict.fromkeys(range(20, 26), (front, "front", dim))
    spec |= {i: (side_b, "side", ["too_dark", "occluded", "blurry"]) for i in range(40, 47)}
    reads = {i: _fr(i, parts, view, problems) for i, (parts, view, problems) in spec.items()}
    views = {i: _rv(i, float(i), view) for i, (_, view, _) in spec.items()}
    frames = [_sel(i, float(i)) for i in range(47)]
    picked = wk.pick_condition_images(reads, views, frames)
    by_part = {
        part: [p.frame_no for p in picked if part in p.parts]
        for part in (wk.ConditionPart.HEADLIGHT, wk.ConditionPart.MIRROR, wk.ConditionPart.FRONT_WHEEL)
    }
    assert by_part[wk.ConditionPart.HEADLIGHT] == [22]  # front run 20-25, median 22.5, tie: lower index
    assert by_part[wk.ConditionPart.MIRROR] == [3, 43]  # one per side pass; frames 0-2 also blurry
    assert by_part[wk.ConditionPart.FRONT_WHEEL] == [3, 43]
    assert [p.frame_no for p in picked if wk.ConditionPart.REAR_WHEEL in p.parts] == [43]


def test_picking_uses_glare_frames_only_as_a_last_resort() -> None:
    spec = {i: (["headlight"], "front") for i in range(4)}
    reads, views, frames = _scene_inputs(spec)
    reads[0] = _fr(0, ["headlight"], "front", ["glare"])
    assert wk.pick_condition_images(reads, views, frames)[0].frame_no != 0
    all_glare = {i: _fr(i, ["headlight"], "front", ["glare"]) for i in range(4)}
    assert wk.pick_condition_images(all_glare, views, frames)


def test_picking_with_no_relevant_parts_returns_nothing() -> None:
    reads, views, frames = _scene_inputs({i: (["front_door", "roof"], "side") for i in range(5)})
    assert wk.pick_condition_images(reads, views, frames) == []


# ------------------------------------------------------------------------------------- E5 per-stage models


@dataclass
class _NamedLLM(ScriptedLLM):
    name: str = "fake-l5"

    @property
    def model_id(self) -> str:
        return self.name


def _named(name: str, **overrides: Handler) -> _NamedLLM:
    handlers: dict[str, Handler] = {
        "survey": _survey,
        "detect": _front_detect,
        "verify": _verify,
        **overrides,
    }
    return _NamedLLM(name=name, **handlers)  # type: ignore[arg-type]


def _stage_setup(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, **settings_kw: Any
) -> tuple[_NamedLLM, dict[str, _NamedLLM]]:
    settings = Settings(
        _env_file=None, output_dir=tmp_path / "outputs", **{"l5_refine_boxes": False, **settings_kw}
    )  # type: ignore[call-arg]
    monkeypatch.setattr(wk, "get_settings", lambda: settings)
    default = _named("m-default", condition=_condition(_judgement(1, "headlight", "ok")))
    others = {
        "m-detect": _named("m-detect"),
        "m-cond": _named("m-cond", condition=_condition(_judgement(1, "headlight", "ok"))),
    }
    monkeypatch.setattr(wk, "default_client", lambda: default)
    monkeypatch.setattr(wk, "_client_for_model", lambda model: others[model])
    return default, others


def test_stage_model_overrides_route_only_their_stage(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default, others = _stage_setup(
        monkeypatch,
        tmp_path,
        l5_condition_check=True,
        l5_detect_model="m-detect",
        l5_condition_model="m-cond",
    )
    result = wk.analyse_video(video, element_id="car", workers=1)
    assert set(others["m-detect"].calls) == {"DetectBatchRead"}
    assert others["m-cond"].calls == ["ConditionRead"]
    assert "DetectBatchRead" not in default.calls and "ConditionRead" not in default.calls
    assert "SurveyRead" in default.calls
    assert result.meta.extra["detect_model"] == "m-detect"
    assert result.meta.extra["condition_model"] == "m-cond"


def test_blank_stage_override_means_default_client_and_unchanged_meta(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    default, others = _stage_setup(
        monkeypatch, tmp_path, l5_condition_check=True, l5_detect_model="  ", l5_condition_model=""
    )
    result = wk.analyse_video(video, element_id="car", workers=1)
    assert not others["m-detect"].calls and not others["m-cond"].calls
    assert {"DetectBatchRead", "ConditionRead"} <= set(default.calls)
    assert "detect_model" not in result.meta.extra and "condition_model" not in result.meta.extra


def test_injected_client_serves_every_stage_despite_overrides(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, others = _stage_setup(monkeypatch, tmp_path, l5_detect_model="m-detect")
    injected = _named("m-injected")
    result = wk.analyse_video(video, element_id="car", client=injected, workers=1)
    assert "DetectBatchRead" in injected.calls and not others["m-detect"].calls
    assert "detect_model" not in result.meta.extra


def test_unavailable_override_model_gives_typed_error_not_a_crash(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage_setup(monkeypatch, tmp_path, l5_detect_model="m-detect")

    def refuse(_model: str) -> _NamedLLM:
        raise ExternalServiceError("no access to model")

    monkeypatch.setattr(wk, "_client_for_model", refuse)
    result = wk.analyse_video(video, element_id="car", workers=1)
    assert result.status is Status.ERROR and not result.damages


def test_call_budget_stays_28_with_condition_on_and_overrides(
    video: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _stage_setup(monkeypatch, tmp_path, l5_condition_check=True, l5_detect_model="m-detect")
    assert wk.MAX_CALLS_PER_VIDEO == 28
    result = wk.analyse_video(video, element_id="car", workers=1)
    assert result.meta.extra["llm_calls"] <= wk.MAX_CALLS_PER_VIDEO
