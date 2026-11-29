"""Diff calibration harness: scoring core, overrides, pair parsing, halves seam, CLI errors. Synthetic data only."""

from __future__ import annotations

import importlib.util
import inspect
import json
import sys
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

import rodi.damage.diff as diff_module
from rodi.contracts import (
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    Evidence,
    InspectionKind,
    Side,
    Status,
    TimeRange,
    WalkaroundResult,
)

_PATH = Path(__file__).resolve().parents[2] / "eval" / "l5_diff_calib.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("l5_diff_calib_under_test", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


cal = _load()


def _item(damage_id: str, part: CarPart, side: Side | None, start_s: float = 5.0) -> DamageItem:
    return DamageItem(
        damage_id=damage_id,
        number=int(damage_id[1:]),
        zone=CarZone(part=part, side=side),
        damage_type=DamageType.SCRATCH,
        description_es="desperfecto",
        confidence=0.8,
        status=DamageStatus.PENDING_VERIFICATION,
        seen=[TimeRange(start_s=start_s, end_s=start_s + 1.0)],
    )


def _result(element_id: str, damages: list[DamageItem], status: Status = Status.OK) -> WalkaroundResult:
    return WalkaroundResult(
        element_id=element_id,
        kind=InspectionKind.CHECK_IN,
        status=status,
        confidence=0.8,
        damages=damages,
        clean_zones=[],
        reason="unusable" if status is Status.UNMEASURABLE else None,
        meta={"method": "fake"},
    )


def _gt(rows: list[tuple[CarPart, Side | None, float]]) -> dict[str, object]:
    return {
        "items": [
            {
                "number": i + 1,
                "zones": [{"part": part.value, "side": side.value if side else None}],
                "families": ["surface"],
                "high": True,
                "seen": [{"start_s": t, "end_s": t + 1.0}],
                "seen_whole_video": False,
            }
            for i, (part, side, t) in enumerate(rows)
        ]
    }


DOOR = _item("d1", CarPart.FRONT_DOOR, Side.LEFT, 5.0)
BUMPER = _item("d2", CarPart.REAR_BUMPER, None, 20.0)
GT_ROWS = [
    (CarPart.FRONT_DOOR, Side.LEFT, 5.0),
    (CarPart.REAR_BUMPER, None, 20.0),
    (CarPart.ROOF, None, 40.0),
]


# ------------------------------------------------------------------------------------------ scoring core


def test_selfpair_of_identical_results_has_no_false_new() -> None:
    result = _result("a", [DOOR, BUMPER])
    counts = cal.score_selfpair(result, result)
    assert counts["false_new"] == 0 and counts["false_not_seen"] == 0
    assert counts["matched"] == 2 and counts["n_out"] == 2


def test_selfpair_counts_unmatched_checkout_item_as_false_new_and_unfixable() -> None:
    cin = _result("a", [DOOR])
    cout = _result("b", [DOOR, BUMPER])
    counts = cal.score_selfpair(cin, cout)
    assert counts["false_new"] == 1
    assert counts["strong"] == 0  # no zone listed clean at check-in -> hedged, not a strong false claim
    assert counts["fixable"] == 0  # nothing compatible left at check-in


def test_selfpair_not_comparable_when_a_result_is_unusable() -> None:
    bad = _result("a", [], status=Status.UNMEASURABLE)
    counts = cal.score_selfpair(bad, _result("b", [DOOR]))
    assert counts["not_comparable"] == 1 and counts["pairs"] == 0


def test_plant_finds_every_removable_gt_row_and_counts_engine_miss() -> None:
    result = _result("a", [DOOR, BUMPER])
    counts = cal.score_plant(result, result, cal.l5_eval.gt_items_for("x", _gt(GT_ROWS)))
    assert counts["plants"] == 2 and counts["found"] == 2
    assert counts["engine_miss"] == 1  # roof row has no check-out item
    assert counts["found:door"] == 1 and counts["found:bumper"] == 1


def test_plant_on_empty_result_is_all_engine_miss() -> None:
    empty = _result("a", [])
    counts = cal.score_plant(empty, empty, cal.l5_eval.gt_items_for("x", _gt(GT_ROWS)))
    assert counts["plants"] == 0 and counts["engine_miss"] == 3


def test_transplant_of_far_away_item_is_new() -> None:
    cin = _result("a", [DOOR])
    counts = cal.score_transplant(cin, cin, [BUMPER])
    assert counts["transplants"] == 1 and counts["found"] == 1


def test_cross_counts_chance_matches_over_min_items() -> None:
    a = _result("a", [DOOR, BUMPER])
    b = _result("b", [_item("d1", CarPart.FRONT_DOOR, Side.LEFT)])
    counts = cal.score_cross(a, b)
    assert counts["matched"] == 1 and counts["denominator"] == 1


# ------------------------------------------------------------------------------------------ overrides, parsing


def test_override_changes_matching_and_is_restored_even_on_error() -> None:
    original = diff_module.MIN_MATCH_SIMILARITY
    neighbour = _result("b", [_item("d1", CarPart.FRONT_WING, Side.LEFT)])
    cin = _result("a", [DOOR])
    assert cal.score_selfpair(cin, neighbour)["false_new"] == 0  # door ~ wing at 0.7
    with cal.overridden({"MIN_MATCH_SIMILARITY": 0.9}):
        assert cal.score_selfpair(cin, neighbour)["false_new"] == 1
    with pytest.raises(RuntimeError), cal.overridden({"MIN_MATCH_SIMILARITY": 0.9}):
        raise RuntimeError("boom")
    assert original == diff_module.MIN_MATCH_SIMILARITY


@pytest.mark.parametrize(
    "spec", ["NOPE=1", "MIN_MATCH_SIMILARITY", "MIN_MATCH_SIMILARITY=abc", "DIAGRAM_SCALE=-1"]
)
def test_bad_override_is_rejected(spec: str) -> None:
    with pytest.raises(cal.CalibError):
        cal.parse_overrides([spec])


def test_pair_parsing_directions_and_rejection() -> None:
    assert cal.parse_pairs("base:base") == [("base", "base")]
    assert cal.parse_pairs("h0:h1") == [("h0", "h1"), ("h1", "h0")]
    for bad in ("h0", "h0:zz", ""):
        with pytest.raises(cal.CalibError):
            cal.parse_pairs(bad)


def test_wilson_interval_bounds_and_empty_sample() -> None:
    lo, hi = cal.wilson(13, 13)
    assert hi == pytest.approx(1.0) and 0.7 < lo < 1.0
    assert cal.wilson(0, 0) is None
    assert cal.fmt_rate(0, 0) == "0/0 (n/a)"


# ------------------------------------------------------------------------------------------ halves seam


def test_halves_seam_exists_in_walkaround() -> None:
    import rodi.damage.walkaround as walk

    assert list(inspect.signature(walk._run_detect).parameters) == ["ctx", "plan", "survey"]
    assert "reads" in walk._Detection.__dataclass_fields__


def _call_seam(fn: Any) -> Any:
    return fn(None, None, None)


def test_frame_parity_filter_keeps_one_parity_and_restores() -> None:
    import rodi.damage.walkaround as walk

    original = walk._run_detect
    detection = walk._Detection(reads={0: "a", 1: "b", 2: "c", 3: "d"})  # type: ignore[dict-item]
    walk._run_detect = lambda ctx, plan, survey: detection
    try:
        patched_base = walk._run_detect
        state = {"parity": 1}
        with cal.frame_parity_filter(state):
            assert sorted(_call_seam(walk._run_detect).reads) == [1, 3]
        assert walk._run_detect is patched_base
    finally:
        walk._run_detect = original


# ------------------------------------------------------------------------------------------ CLI


def _write(path: Path, result: WalkaroundResult) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(result.model_dump_json() + "\n", encoding="utf-8")


def _setup(tmp_path: Path, cars: tuple[str, ...] = ("angel", "bea")) -> tuple[Path, Path]:
    gt_path = tmp_path / "ground_truth.json"
    gt_path.write_text(
        json.dumps({"cars": {c: {"video": f"{c}.mp4", **_gt(GT_ROWS)} for c in (*cars, "elisenda")}}),
        encoding="utf-8",
    )
    pred = tmp_path / "pred"
    for car in cars:
        _write(pred / f"{car}.json", _result(car, [DOOR, BUMPER]))
    return gt_path, pred


def test_score_cli_prints_counts_only_and_plant_is_complete(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, pred = _setup(tmp_path)
    code = cal.main(
        ["score", "--pairs", "base:base", "--split", "tune", "--gt", str(gt_path), "--pred-dir", str(pred)]
    )
    out = capsys.readouterr().out
    assert code == 0
    assert "plant: found 4/4" in out and "engine_miss 2" in out
    assert "selfpair:" in out and "transplant:" in out and "cross:" in out
    assert "angel" not in out and ".mp4" not in out  # no car names or file names in the output


def test_score_cli_missing_result_file_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gt_path, pred = _setup(tmp_path)
    (pred / "bea.json").unlink()
    code = cal.main(["score", "--gt", str(gt_path), "--pred-dir", str(pred)])
    assert code == 2 and "missing result file" in capsys.readouterr().err


def test_score_cli_missing_halves_exits_2(tmp_path: Path) -> None:
    gt_path, pred = _setup(tmp_path)
    args = ["score", "--pairs", "h0:h1", "--gt", str(gt_path), "--pred-dir", str(pred)]
    assert cal.main([*args, "--halves-dir", str(tmp_path / "none")]) == 2


def test_score_cli_unreadable_result_exits_2(tmp_path: Path) -> None:
    gt_path, pred = _setup(tmp_path)
    (pred / "angel.json").write_text("{not json", encoding="utf-8")
    assert cal.main(["score", "--gt", str(gt_path), "--pred-dir", str(pred)]) == 2


def test_score_cli_empty_results_report_na_not_a_made_up_rate(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, pred = _setup(tmp_path)
    for car in ("angel", "bea"):
        _write(pred / f"{car}.json", _result(car, []))
    code = cal.main(["score", "--gt", str(gt_path), "--pred-dir", str(pred)])
    out = capsys.readouterr().out
    assert code == 0 and "plant: found 0/0 (n/a)" in out and "chance_match 0/0 (n/a)" in out


@pytest.mark.parametrize(
    "argv",
    [
        [],
        ["bogus"],
        ["score", "--split", "nope"],
        ["score", "--pairs", "base:zz"],
        ["score", "--set", "NOPE=1"],
        ["score", "--modes", "plant,bogus"],
        ["halves", "--cars", "angel", "--split", "heldout"],
    ],
)
def test_bad_arguments_exit_2(argv: list[str], tmp_path: Path) -> None:
    gt_path, _ = _setup(tmp_path)
    extra = ["--gt", str(gt_path)] if argv and argv[0] in ("score", "halves") else []
    assert cal.main([*argv, *extra]) == 2


def test_score_cli_restores_constants_after_set(tmp_path: Path) -> None:
    gt_path, pred = _setup(tmp_path)
    before = diff_module.MIN_MATCH_SIMILARITY
    code = cal.main(
        ["score", "--gt", str(gt_path), "--pred-dir", str(pred), "--set", "MIN_MATCH_SIMILARITY=0.6"]
    )
    assert code == 0 and before == diff_module.MIN_MATCH_SIMILARITY


def test_halves_without_dataset_is_a_noop_exit_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gt_path, _ = _setup(tmp_path)
    code = cal.main(["halves", "--gt", str(gt_path), "--dataset-dir", str(tmp_path / "absent")])
    assert code == 0 and "not found" in capsys.readouterr().out


def test_run_halves_writes_both_parities_and_aborts_on_non_verify_miss(tmp_path: Path) -> None:
    gt_path, _ = _setup(tmp_path)
    gt = json.loads(gt_path.read_text(encoding="utf-8"))
    dataset = tmp_path / "ds"
    dataset.mkdir()
    (dataset / "angel.mp4").write_bytes(b"x")
    calls: list[str] = []

    def fake_analyse(video: Path, *, element_id: str, kind: InspectionKind) -> WalkaroundResult:
        calls.append(element_id)
        return _result(element_id, [DOOR])

    out = tmp_path / "halves"
    written, misses = cal.run_halves(gt, ["angel"], dataset, out, fake_analyse)
    assert written == 2 and calls == ["angel_h0", "angel_h1"] and sum(misses.values()) == 0
    assert (out / "angel_h0.json").is_file() and (out / "angel_h1.json").is_file()

    def missing_analyse(video: Path, *, element_id: str, kind: InspectionKind) -> WalkaroundResult:
        raise AssertionError("must not run for a missing video")

    with pytest.raises(cal.CalibError):
        cal.run_halves(gt, ["bea"], dataset, out, missing_analyse)


# ------------------------------------------------------------------------------------------ make-reversed / reshoot


def _write_video(path: Path, n_frames: int = 12, fps: float = 10.0) -> None:
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter.fourcc(*"mp4v"), fps, (64, 48))
    assert writer.isOpened()
    for i in range(n_frames):
        writer.write(np.full((48, 64, 3), 20 * i, dtype=np.uint8))  # brightness encodes the frame index
    writer.release()


def _mean_levels(path: Path) -> list[float]:
    import cv2

    cap = cv2.VideoCapture(str(path))
    levels: list[float] = []
    while True:
        ok, frame = cap.read()
        if not ok:
            break
        levels.append(float(frame.mean()))
    cap.release()
    return levels


def test_reverse_video_reverses_frame_order_and_keeps_count(tmp_path: Path) -> None:
    source, target = tmp_path / "a.mp4", tmp_path / "out" / "a.mp4"
    _write_video(source)
    n_read, n_written = cal.reverse_video(source, target)
    assert n_read == n_written == 12 and abs(cal.count_frames(target) - 12) <= 1
    forward, backward = _mean_levels(source), _mean_levels(target)
    assert backward[0] > backward[-1] and forward[0] < forward[-1]


def test_reverse_video_rejects_unreadable_source(tmp_path: Path) -> None:
    bad = tmp_path / "bad.mp4"
    bad.write_bytes(b"not a video")
    with pytest.raises(cal.CalibError):
        cal.reverse_video(bad, tmp_path / "o.mp4")


def test_make_reversed_cli_missing_video_exits_2_and_no_dataset_exits_0(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, _ = _setup(tmp_path)
    dataset = tmp_path / "ds"
    dataset.mkdir()
    args = ["make-reversed", "--gt", str(gt_path), "--out-dir", str(tmp_path / "rev")]
    assert cal.main([*args, "--dataset-dir", str(dataset)]) == 2
    assert cal.main([*args, "--dataset-dir", str(tmp_path / "absent")]) == 0


def test_unreverse_maps_timestamps_to_duration_minus_t_and_swaps_range_ends() -> None:
    item = _item("d1", CarPart.FRONT_DOOR, Side.LEFT, 5.0)  # seen 5.0 - 6.0
    item = item.model_copy(update={"evidence": [Evidence(timestamp_s=5.5, frame_ref="f.jpg")]})
    mapped = cal.unreverse_result(_result("x", [item]), 30.0)
    out = mapped.damages[0]
    assert (out.seen[0].start_s, out.seen[0].end_s) == (24.0, 25.0)
    assert out.evidence[0].timestamp_s == pytest.approx(24.5)
    assert item.seen[0].start_s == 5.0  # input not mutated


def test_unreverse_clamps_into_the_video_and_rejects_bad_duration() -> None:
    late = _item("d1", CarPart.ROOF, None, 29.5)  # seen 29.5 - 30.5 on a 30 s video
    out = cal.unreverse_result(_result("x", [late]), 30.0).damages[0]
    assert out.seen[0].start_s == 0.0 and out.seen[0].end_s == pytest.approx(0.5)
    for bad in (0.0, -1.0, float("nan")):
        with pytest.raises(cal.CalibError):
            cal.unreverse_result(_result("x", [late]), bad)


def _llm_client(tmp_path: Path) -> tuple[Any, Any, Any, list[str]]:
    from pydantic import BaseModel

    from rodi.llm import CachedVisionClient, ImageInput, RawResult

    class Out(BaseModel):
        x: int

    network: list[str] = []

    class Client(CachedVisionClient):
        provider_name = "test"  # type: ignore[assignment]

        def _call_provider(self, *, prompt, images, json_schema):  # type: ignore[no-untyped-def]
            network.append(prompt)
            return RawResult(text='{"x": 1}', usage={}, response_id=None)

        def _is_transient(self, exc: BaseException) -> bool:
            return False

    image = ImageInput(data=b"\xff\xd8abc", mime_type="image/jpeg")
    return Client(model="m", cache_dir=tmp_path), Out, image, network


def test_live_call_guard_raises_before_the_call_that_exceeds_the_cap(tmp_path: Path) -> None:
    client, out, image, network = _llm_client(tmp_path)
    original = type(client).__mro__[1]._request
    with cal.live_call_guard(2) as stats:
        for i in range(2):
            client.generate_structured(prompt=f"p{i}", images=[image], schema=out, prompt_version="v")
        with pytest.raises(cal.LiveBudgetExceeded):
            client.generate_structured(prompt="p2", images=[image], schema=out, prompt_version="v")
        client.generate_structured(
            prompt="p0", images=[image], schema=out, prompt_version="v"
        )  # cache hit: free
    assert stats["live"] == 2 and stats["refused"] == 1 and len(network) == 2  # never reached the provider
    assert type(client).__mro__[1]._request is original  # patch restored


def test_live_call_guard_zero_cap_blocks_everything(tmp_path: Path) -> None:
    client, out, image, network = _llm_client(tmp_path)
    with cal.live_call_guard(0), pytest.raises(cal.LiveBudgetExceeded):
        client.generate_structured(prompt="p", images=[image], schema=out, prompt_version="v")
    assert network == []


def _reshoot_setup(tmp_path: Path, cars: tuple[str, ...], calls: int = 5) -> tuple[Path, Path, Path]:
    base, rev, out = tmp_path / "pred", tmp_path / "rev", tmp_path / "shoot"
    for car in cars:
        result = _result(car, [DOOR, BUMPER])
        result = result.model_copy(
            update={"meta": result.meta.model_copy(update={"model": "m1", "extra": {"llm_calls": calls}})}
        )
        _write(base / f"{car}.json", result)
        rev.mkdir(parents=True, exist_ok=True)
        (rev / f"{car}.mp4").write_bytes(b"x")
    return base, rev, out


def _fresh(element_id: str, items: list[DamageItem], model: str = "m1", status: Status = Status.OK) -> Any:
    from rodi.contracts import VideoInfo

    result = _result(element_id, items, status)
    return result.model_copy(
        update={
            "meta": result.meta.model_copy(update={"model": model}),
            "video": VideoInfo(filename="v.mp4", duration_s=30.0, fps=10.0, width_px=64, height_px=48),
        }
    )


def test_reshoot_runs_probe_first_maps_timestamps_and_skips_over_budget(tmp_path: Path) -> None:
    base, rev, out = _reshoot_setup(tmp_path, ("angel", "bea", "sergi"))
    order: list[str] = []

    def analyse(video: Path, *, element_id: str, kind: InspectionKind) -> WalkaroundResult:
        order.append(element_id)
        return _fresh(element_id, [DOOR, BUMPER])

    outcome = cal.run_reshoot(
        ["angel", "bea", "sergi"], base_dir=base, reversed_dir=rev, out_dir=out, max_live=10, analyse=analyse
    )
    # fake analyse spends nothing, so the budget check uses spent=0 and nothing is skipped; order is probe first
    assert order == ["bea_rv", "angel_rv", "sergi_rv"] and outcome.done == ["bea", "angel", "sergi"]
    saved = cal.l5_eval.load_result(out / "bea.json")
    assert saved.damages[0].seen[0].start_s == 24.0  # 30 - 6.0


def test_reshoot_skips_cars_whose_estimate_exceeds_the_cap(tmp_path: Path) -> None:
    base, rev, out = _reshoot_setup(tmp_path, ("angel", "bea"), calls=5)
    outcome = cal.run_reshoot(
        ["angel", "bea"],
        base_dir=base,
        reversed_dir=rev,
        out_dir=out,
        max_live=4,
        analyse=lambda *a, **k: _fresh("x", []),
    )
    assert outcome.skipped == ["bea", "angel"] and outcome.done == [] and not (out / "bea.json").exists()


def test_reshoot_stops_when_the_guard_refuses_a_call(tmp_path: Path) -> None:
    client, schema, image, _ = _llm_client(tmp_path / "cache")
    base, rev, out = _reshoot_setup(tmp_path, ("bea", "angel"), calls=1)

    def analyse(video: Path, *, element_id: str, kind: InspectionKind) -> WalkaroundResult:
        for i in range(3):  # three live calls attempted against a cap of 2
            try:
                client.generate_structured(
                    prompt=f"{element_id}{i}", images=[image], schema=schema, prompt_version="v"
                )
            except cal.LiveBudgetExceeded:
                break
        return _fresh(element_id, [DOOR, BUMPER])

    outcome = cal.run_reshoot(
        ["bea", "angel"], base_dir=base, reversed_dir=rev, out_dir=out, max_live=2, analyse=analyse
    )
    assert outcome.live == 2 and outcome.stopped is not None and "guard refused" in outcome.stopped
    assert outcome.done == [] and not (out / "bea.json").exists()


def test_reshoot_stops_on_model_mismatch_and_keeps_rejected_copy(tmp_path: Path) -> None:
    base, rev, out = _reshoot_setup(tmp_path, ("bea", "angel"))
    outcome = cal.run_reshoot(
        ["bea", "angel"],
        base_dir=base,
        reversed_dir=rev,
        out_dir=out,
        max_live=50,
        analyse=lambda v, *, element_id, kind: _fresh(element_id, [DOOR, BUMPER], model="other"),
    )
    assert outcome.stopped and "model ids differ" in outcome.stopped and outcome.done == []
    assert (out / "bea.rejected.json").is_file() and not (out / "bea.json").exists()


def test_reshoot_probe_failure_stops_after_saving_the_probe(tmp_path: Path) -> None:
    base, rev, out = _reshoot_setup(tmp_path, ("bea", "angel"))
    many = [_item(f"d{i}", CarPart.ROOF, None, float(i)) for i in range(1, 6)]  # 5 items vs base 2: > 2x
    outcome = cal.run_reshoot(
        ["bea", "angel"],
        base_dir=base,
        reversed_dir=rev,
        out_dir=out,
        max_live=50,
        analyse=lambda v, *, element_id, kind: _fresh(element_id, many),
    )
    assert outcome.done == ["bea"] and outcome.stopped and outcome.stopped.startswith("probe bea")


def test_probe_failure_rule_boundaries() -> None:
    base = _result("b", [DOOR, BUMPER])
    assert cal.probe_failure(base, _result("f", [DOOR])) is None  # 0.5x
    assert (
        cal.probe_failure(base, _result("f", [_item(f"d{i}", CarPart.ROOF, None) for i in range(1, 5)]))
        is None
    )  # 2x
    assert cal.probe_failure(base, _result("f", [])) is not None
    assert cal.probe_failure(base, _result("f", [DOOR, BUMPER], Status.UNMEASURABLE)) is not None


def test_reshoot_cli_bad_input_exits_2(tmp_path: Path) -> None:
    gt_path, pred = _setup(tmp_path)
    base = [
        "reshoot",
        "--gt",
        str(gt_path),
        "--pred-dir",
        str(pred),
        "--reversed-dir",
        str(tmp_path / "none"),
    ]
    assert cal.main(base) == 2  # --max-live-calls is required
    assert cal.main([*base, "--max-live-calls", "-1"]) == 2
    assert cal.main([*base, "--max-live-calls", "5"]) == 2  # reversed videos missing


def test_reversed_set_path_and_pairs_parse() -> None:
    assert cal.parse_pairs("base:rv") == [("base", "rv"), ("rv", "base")]
    path = cal.set_path("rv", "bea", Path("p"), Path("d/halves"))
    assert path == Path("d/reshoot/bea.json")


def test_probe_rule_uses_absolute_slack_for_a_tiny_base() -> None:
    base = _result("b", [DOOR])
    three = [_item(f"d{i}", CarPart.ROOF, None) for i in range(1, 4)]
    assert cal.probe_failure(base, _result("f", three)) is None  # 1 -> 3 is a normal re-shoot difference
    five = [_item(f"d{i}", CarPart.ROOF, None) for i in range(1, 6)]
    assert cal.probe_failure(base, _result("f", five)) is not None  # 1 -> 5 exceeds the slack


def _with_models(result: Any, models: str | None) -> Any:
    extra = dict(result.meta.extra)
    if models is not None:
        extra["models"] = models
    return result.model_copy(update={"meta": result.meta.model_copy(update={"extra": extra})})


def test_reshoot_read_by_the_main_model_matches_a_base_with_one_fallback_answer() -> None:
    base = _with_models(_fresh("b", [DOOR], model="mini"), "gemini,mini")
    assert cal.same_models(base, _fresh("f", [DOOR], model="mini"))


def test_reshoot_read_by_a_model_the_base_never_used_is_rejected() -> None:
    base = _fresh("b", [DOOR], model="mini")
    assert not cal.same_models(base, _fresh("f", [DOOR], model="big"))
    assert not cal.same_models(base, _with_models(_fresh("f", [DOOR], model="mini"), "big,mini"))
