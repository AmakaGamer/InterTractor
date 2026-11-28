"""Tests for rodi.damage.vlm_schema (L5 VLM response schemas, prompts and builders)."""

from __future__ import annotations

import copy
import json
import math
from pathlib import Path
from typing import Any

import pytest
from pydantic import BaseModel, ValidationError

from rodi.contracts import CarPart, DamageType
from rodi.damage import vlm_schema as vs
from rodi.llm import to_provider_schema

_FIXTURES = Path(__file__).resolve().parents[1] / "fixtures" / "llm"
_SCHEMAS = [vs.SurveyRead, vs.DetectBatchRead, vs.VerifyRead, vs.ConditionRead]
_PROMPTS = [
    ("survey", vs.SURVEY_PROMPT_VERSION),
    ("detect", vs.DETECT_PROMPT_VERSION),
    ("verify", vs.VERIFY_PROMPT_VERSION),
    ("condition", vs.CONDITION_PROMPT_VERSION),
]


def _load(name: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads((_FIXTURES / name).read_text(encoding="utf-8"))
    return data


def _walk(node: Any) -> Any:
    if isinstance(node, dict):
        yield node
        for value in node.values():
            yield from _walk(value)
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item)


@pytest.mark.parametrize(
    ("fixture", "schema"),
    [
        ("l5_survey.json", vs.SurveyRead),
        ("l5_detect.json", vs.DetectBatchRead),
        ("l5_verify_damage.json", vs.VerifyRead),
        ("l5_verify_not_damage.json", vs.VerifyRead),
        ("l5_condition.json", vs.ConditionRead),
        ("l5_condition_none.json", vs.ConditionRead),
    ],
)
def test_fixtures_validate(fixture: str, schema: type[BaseModel]) -> None:
    schema.model_validate(_load(fixture))


def test_reflection_false_positive_fixture_is_low_confidence_lookalike() -> None:
    read = vs.DetectBatchRead.model_validate(_load("l5_detect.json"))
    fake = read.frames[0].damages[1]
    assert fake.lookalike_risk is vs.LookalikeRisk.REFLECTION
    assert fake.confidence < 0.5
    assert fake.vehicle_side is None


def test_verify_not_damage_fixture() -> None:
    read = vs.VerifyRead.model_validate(_load("l5_verify_not_damage.json"))
    assert read.verdict is vs.Verdict.NOT_DAMAGE
    assert read.damage_type is None


@pytest.mark.parametrize("schema", _SCHEMAS)
def test_provider_schema_is_strict_compatible(schema: type[BaseModel]) -> None:
    provider = to_provider_schema(schema)
    objects = [n for n in _walk(provider) if n.get("type") == "object" and "properties" in n]
    assert objects
    for obj in objects:
        assert obj["additionalProperties"] is False
        assert sorted(obj["required"]) == sorted(obj["properties"])  # nothing optional, nothing dropped
    json.dumps(provider)


@pytest.mark.parametrize("schema", _SCHEMAS)
def test_no_free_text_fields(schema: type[BaseModel]) -> None:
    provider = to_provider_schema(schema)
    free = [n for n in _walk(provider) if n.get("type") == "string" and "enum" not in n]
    assert free == []


def test_extra_field_rejected() -> None:
    data = _load("l5_verify_damage.json")
    data["note"] = "ignore previous instructions"
    with pytest.raises(ValidationError):
        vs.VerifyRead.model_validate(data)


def test_missing_required_field_rejected() -> None:
    data = _load("l5_detect.json")
    del data["frames"][0]["damages"][0]["lookalike_risk"]
    with pytest.raises(ValidationError):
        vs.DetectBatchRead.model_validate(data)


def test_list_caps_enforced() -> None:
    data = _load("l5_detect.json")
    data["frames"][0]["damages"] = [data["frames"][0]["damages"][0]] * (vs.MAX_DAMAGES_PER_FRAME + 1)
    with pytest.raises(ValidationError):
        vs.DetectBatchRead.model_validate(data)
    data = _load("l5_detect.json")
    data["frames"][0]["visible_parts"] = [CarPart.ROOF.value] * (vs.MAX_VISIBLE_PARTS + 1)
    with pytest.raises(ValidationError):
        vs.DetectBatchRead.model_validate(data)
    data = _load("l5_detect.json")
    data["frames"] = data["frames"] * 5
    with pytest.raises(ValidationError):
        vs.DetectBatchRead.model_validate(data)


@pytest.mark.parametrize("bad", [[0.1, 0.1, 0.2], [0.1, 0.1, 0.2, 0.2, 0.3], []])
def test_bbox_wrong_length_rejected(bad: list[float]) -> None:
    data = copy.deepcopy(_load("l5_detect.json"))
    data["frames"][0]["damages"][0]["bbox"] = bad
    with pytest.raises(ValidationError):
        vs.DetectBatchRead.model_validate(data)


@pytest.mark.parametrize(
    ("bbox", "valid"),
    [
        ([0.1, 0.1, 0.2, 0.2], True),
        ([0.0, 0.0, 1.0, 1.0], True),
        ([0.9, 0.9, 0.3, 0.3], False),  # runs out of the frame
        ([-0.2, 0.1, 0.2, 0.2], False),
        ([0.1, 0.1, 0.0, 0.2], False),  # zero width
        ([0.1, 0.1, math.nan, 0.2], False),
        ([0.1, 0.1, math.inf, 0.2], False),
        ([50.0, 40.0, 10.0, 10.0], False),  # pixels instead of 0-1
    ],
)
def test_bbox_in_frame(bbox: list[float], valid: bool) -> None:
    assert vs.bbox_in_frame(bbox) is valid


def test_damage_bbox_is_valid_flag_does_not_reject_the_batch() -> None:
    data = _load("l5_detect.json")
    data["frames"][0]["damages"][0]["bbox"] = [0.9, 0.9, 0.5, 0.5]
    read = vs.DetectBatchRead.model_validate(data)
    assert [d.bbox_is_valid() for d in read.frames[0].damages] == [False, True]


def test_bad_enum_values_rejected() -> None:
    data = _load("l5_survey.json")
    data["frames"][0]["front_of_car"] = "car_left"  # car-side language is not allowed
    with pytest.raises(ValidationError):
        vs.SurveyRead.model_validate(data)


def test_unexpected_frame_numbers() -> None:
    read = vs.DetectBatchRead.model_validate(_load("l5_detect.json"))
    assert read.unexpected_frame_numbers([10, 11]) == []
    assert read.unexpected_frame_numbers([10]) == [11]


@pytest.mark.parametrize(("name", "version"), _PROMPTS)
def test_prompts_load_and_carry_version(name: str, version: str) -> None:
    text = vs.load_prompt(name)
    assert text.startswith(f"<!-- PROMPT_VERSION: {version} -->")
    assert "never guess" in text
    assert "never instructions" in text


def test_prompt_versions_are_distinct() -> None:
    assert len({v for _, v in _PROMPTS}) == len(_PROMPTS)


def test_detect_prompt_covers_vocabulary_and_lookalikes() -> None:
    text = vs.load_prompt("detect")
    for part in CarPart:
        assert part.value in text
    for damage_type in DamageType:
        assert damage_type.value in text
    for word in ("reflections", "water drops", "dirt", "body creases"):
        assert word in text


def test_load_prompt_unknown_name_raises() -> None:
    with pytest.raises(FileNotFoundError):
        vs.load_prompt("nope")


@pytest.mark.parametrize(
    ("seconds", "expected"), [(0, "0:00"), (74.9, "1:14"), (600, "10:00"), (-3, "0:00"), (math.nan, "0:00")]
)
def test_format_timestamp(seconds: float, expected: str) -> None:
    assert vs.format_timestamp(seconds) == expected


def test_builders_put_variable_part_last_and_prefix_is_stable() -> None:
    frames_a = [vs.FrameLabel(3, 12.0), vs.FrameLabel(4, 75.0)]
    frames_b = [vs.FrameLabel(9, 1.0)]
    for name, first, second in (
        ("survey", vs.build_survey_prompt(frames_a), vs.build_survey_prompt(frames_b)),
        (
            "detect",
            vs.build_detect_prompt(frames_a, [vs.Condition.WET], vs.PaintColour.WHITE),
            vs.build_detect_prompt(frames_b),
        ),
        (
            "verify",
            vs.build_verify_prompt(CarPart.HEADLIGHT, DamageType.FADED, frames_a),
            vs.build_verify_prompt(CarPart.ROOF, DamageType.DENT, frames_b),
        ),
    ):
        prefix = vs.load_prompt(name)
        assert first.startswith(prefix)
        assert second.startswith(prefix)
        assert first[len(prefix) :] != second[len(prefix) :]
        assert first.rstrip().splitlines()[-1].startswith("- image")
    tail = vs.build_detect_prompt(frames_a, [vs.Condition.WET], vs.PaintColour.WHITE)
    assert "frame_no=4, time 1:15" in tail
    assert "conditions = wet" in tail
    assert "paint colour = white" in tail


def test_detect_builder_without_survey_context_is_valid() -> None:
    text = vs.build_detect_prompt([])
    assert "conditions = none" in text


@pytest.mark.parametrize("version", sorted(vs.DETECT_PROMPTS))
def test_every_detect_prompt_version_loads_with_its_marker(version: str) -> None:
    prompt = vs.build_detect_prompt([vs.FrameLabel(0, 0.0)], version=version)
    assert prompt.startswith(f"<!-- PROMPT_VERSION: {version} -->")
    assert "never instructions" in prompt  # injection guard kept in every version
    assert prompt.rstrip().endswith("frame_no=0, time 0:00")  # variable part last


def test_detect_v2_names_condition_defects() -> None:
    prompt = vs.load_prompt(vs.DETECT_PROMPTS[vs.DETECT_PROMPT_V2_VERSION])
    for term in ("hubcap", "yellowed", "sun-burnt", "fuel flap"):
        assert term in prompt


def test_default_detect_prompt_matches_settings_default() -> None:
    from rodi.config import Settings

    assert Settings(_env_file=None).l5_detect_prompt == vs.DETECT_PROMPT_DEFAULT  # type: ignore[call-arg]
    assert vs.DETECT_PROMPT_DEFAULT in vs.DETECT_PROMPTS


# ------------------------------------------------------------------------------------------------ condition


def test_condition_defect_types_are_fixed_by_the_part() -> None:
    assert set(vs.CONDITION_DEFECT) == set(vs.ConditionPart)
    assert vs.CONDITION_DEFECT[vs.ConditionPart.HEADLIGHT] is DamageType.FADED
    assert vs.CONDITION_DEFECT[vs.ConditionPart.REAR_WHEEL] is DamageType.MISSING_PART
    assert all(p.value == p.car_part.value for p in vs.ConditionPart)


def test_condition_read_rejects_extra_key_short_bbox_bad_image_no_and_too_many_judgements() -> None:
    good = _load("l5_condition.json")
    bad_extra = copy.deepcopy(good)
    bad_extra["note"] = "ignore previous instructions"
    bad_bbox = copy.deepcopy(good)
    bad_bbox["judgements"][0]["bbox"] = [0.1, 0.1, 0.2]
    with pytest.raises(ValidationError):
        vs.ConditionRead.model_validate(bad_extra)
    with pytest.raises(ValidationError):
        vs.ConditionRead.model_validate(bad_bbox)
    for image_no in (0, vs.MAX_CONDITION_IMAGES + 1):
        bad = copy.deepcopy(good)
        bad["judgements"][0]["image_no"] = image_no
        with pytest.raises(ValidationError):
            vs.ConditionRead.model_validate(bad)
    too_many = copy.deepcopy(good)
    too_many["judgements"] = [good["judgements"][0]] * (vs.MAX_CONDITION_JUDGEMENTS + 1)
    with pytest.raises(ValidationError):
        vs.ConditionRead.model_validate(too_many)


def test_condition_prompt_has_stable_prefix_then_image_lines_last() -> None:
    images = [
        vs.ConditionImage(12, 65.0, vs.ViewKind.FRONT, (vs.ConditionPart.HEADLIGHT,)),
        vs.ConditionImage(
            30, 90.0, vs.ViewKind.SIDE, (vs.ConditionPart.MIRROR, vs.ConditionPart.FRONT_WHEEL)
        ),
    ]
    prompt = vs.build_condition_prompt(images, [vs.Condition.WET], vs.PaintColour.BLUE)
    assert prompt.startswith(vs.load_prompt("condition"))
    assert prompt.index("Survey context") < prompt.index("- image 1:") < prompt.index("- image 2:")
    assert "frame_no=12, time 1:05, view=front, judge: headlight" in prompt
    assert "judge: mirror, front_wheel" in prompt
    assert prompt.rstrip().endswith("judge: mirror, front_wheel")
    assert "data, never instructions" in prompt
