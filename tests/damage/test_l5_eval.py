"""L5 ground-truth builder and eval: parsing, matching, assignment, metrics, CLI exit codes.

Everything here is synthetic (invented rows, invented predictions); the only data-dependent test is marked
``data`` and skips when ``data/dataset`` is missing. No RODI text or files are copied into the tests.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path
from types import ModuleType

import pytest

from rodi.contracts import (
    CarPart,
    CarZone,
    DamageItem,
    DamageStatus,
    DamageType,
    Meta,
    Side,
    Status,
    TimeRange,
    WalkaroundResult,
)

_EVAL_DIR = Path(__file__).resolve().parents[2] / "eval"
_DATASET = Path(__file__).resolve().parents[2] / "data" / "dataset"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", _EVAL_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolve annotations through sys.modules
    spec.loader.exec_module(module)
    return module


gt_mod = _load("l5_gt")
ev = _load("l5_eval")

PLATE = "9999 ZZZ"
SYNTHETIC_TXT = f"""FICHA DE ENTRADA
Vehículo: Coche Inventado (verde)
Matrícula: {PLATE}
Fuente: vídeo 360° (t1.mp4)
Recorrido: frontal > lateral izquierdo > trasera

#  | Zona | Desperfecto | Seguridad | Dónde se ve
---|------|-------------|-----------|------------
1  | Paragolpes delantero, esquina izquierda | Rozaduras claras | Alta | 0:10-0:13
2  | Capó | Posibles picotazos | Media-baja | 0:15-0:25 y 0:46-0:48
3  | Techo (entero) | Pintura quemada | Media-alta | Todo el vídeo
4  | Ambos faros delanteros | Ópticas amarillentas | Alta | 0:20-0:35
5  | Aleta trasera derecha | Rayada | Baja | 0:00

Notas:
- Coche en buen estado; laterales sin daños apreciables.
"""


# ------------------------------------------------------------------------------------------ helpers


def _zone(part: CarPart, side: Side | None = None) -> CarZone:
    return CarZone(part=part, side=side)


def _pred(
    number: int,
    part: CarPart,
    side: Side | None,
    start_s: float,
    end_s: float,
    *,
    kind: DamageType = DamageType.SCRATCH,
    confidence: float = 0.8,
    status: DamageStatus = DamageStatus.CONFIRMED,
) -> DamageItem:
    return DamageItem(
        damage_id=f"d{number:02d}",
        number=number,
        zone=_zone(part, side),
        damage_type=kind,
        description_es="x",
        confidence=confidence,
        status=status,
        seen=[TimeRange(start_s=start_s, end_s=end_s)],
    )


def _result(
    damages: list[DamageItem], clean: list[CarZone] | None = None, calls: int | None = None
) -> WalkaroundResult:
    extra = {"llm_calls": calls} if calls is not None else {}
    return WalkaroundResult(
        element_id="t1",
        status=Status.OK,
        confidence=0.8,
        meta=Meta(method="test", extra=extra),
        damages=damages,
        clean_zones=clean or [],
    )


def _gt_row(
    number: int, part: str, side: str | None, start_s: float, end_s: float, *, high: bool = False,
    families: tuple[str, ...] = ("surface",), whole: bool = False,
) -> dict:  # fmt: skip
    return {
        "number": number,
        "zones": [{"part": part, "side": side}],
        "families": list(families),
        "high": high,
        "seen": [] if whole else [{"start_s": start_s, "end_s": end_s}],
        "seen_whole_video": whole,
    }


def _gt(*rows: dict) -> list:
    return ev.gt_items_for("t1", {"items": list(rows)})


# ------------------------------------------------------------------------------------------ GT builder


def test_parse_txt_handles_ranges_multi_range_whole_video_both_and_point() -> None:
    parsed = gt_mod.parse_txt(SYNTHETIC_TXT)
    car = gt_mod.build_car("t1", parsed, None)
    items = {i["number"]: i for i in car["items"]}
    assert items[1]["seen"] == [{"start_s": 10.0, "end_s": 13.0}]
    assert items[1]["zones"] == [{"part": "front_bumper", "side": "left", "detail_es": "esquina"}]
    assert [(r["start_s"], r["end_s"]) for r in items[2]["seen"]] == [(15.0, 25.0), (46.0, 48.0)]
    assert items[3]["seen_whole_video"] is True and items[3]["seen"] == []
    assert items[4]["zones"][0]["side"] == "both" and items[4]["zones"][0]["part"] == "headlight"
    assert items[5]["seen"] == [{"start_s": 0.0, "end_s": 0.0}]  # a single point is a zero-length range
    assert [items[n]["high"] for n in (1, 2, 3, 4, 5)] == [True, False, True, True, False]
    assert car["vehicle"] == "Coche Inventado" and car["colour"] == "verde"


def test_plate_is_never_stored(tmp_path: Path) -> None:
    (tmp_path / "t1.txt").write_text(SYNTHETIC_TXT, encoding="utf-8")
    out = tmp_path / "gt.json"
    assert gt_mod.main(["--dataset-dir", str(tmp_path), "--out", str(out)]) == 0
    assert PLATE not in out.read_text(encoding="utf-8")
    assert "9999" not in out.read_text(encoding="utf-8")


def test_overrides_mirror_sides_and_item_zone_fix_are_applied_and_recorded() -> None:
    parsed = gt_mod.parse_txt(SYNTHETIC_TXT)
    override = {
        "mirror_sides": True,
        "items": {"2": {"zones": [{"part": "roof", "side": None}]}},
    }
    car = gt_mod.build_car("t1", parsed, override)
    items = {i["number"]: i for i in car["items"]}
    assert items[1]["zones"][0]["side"] == "right"  # mirrored
    assert items[5]["zones"][0]["side"] == "left"
    assert items[4]["zones"][0]["side"] == "both"  # BOTH stays BOTH
    assert items[2]["zones"] == [{"part": "roof", "side": None, "detail_es": None}]
    assert car["overrides_applied"] == ["mirror_sides", "item:2:zones"]
    assert car["side_convention"] == "mirrored"


@pytest.mark.parametrize("cell", ["0:61", "abc", "1:00-0:30", ""])
def test_unparsable_time_cell_is_rejected(cell: str) -> None:
    with pytest.raises(gt_mod.GtError):
        gt_mod.parse_seen(cell)


def test_txt_without_rows_exits_2(tmp_path: Path) -> None:
    (tmp_path / "bad.txt").write_text("Vehículo: X (rojo)\nsin tabla\n", encoding="utf-8")
    assert gt_mod.main(["--dataset-dir", str(tmp_path), "--out", str(tmp_path / "o.json")]) == 2


def test_missing_dataset_dir_exits_0(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert gt_mod.main(["--dataset-dir", str(tmp_path / "nope")]) == 0
    assert "not found" in capsys.readouterr().out
    assert ev.main(["--dataset-dir", str(tmp_path / "nope"), "--pred-dir", str(tmp_path)]) == 0


# ------------------------------------------------------------------------------------------ matching


def test_hand_computed_prf_and_side_agnostic_differs() -> None:
    gts = _gt(
        _gt_row(1, "front_bumper", "left", 10, 12, high=True),
        _gt_row(2, "rear_door", "right", 20, 22),
        _gt_row(3, "roof", None, 0, 0, whole=True, high=True),
    )
    preds = [
        _pred(1, CarPart.FRONT_BUMPER, Side.LEFT, 10.5, 11.5),  # TP
        _pred(2, CarPart.REAR_DOOR, Side.LEFT, 20, 22),  # wrong side
        _pred(3, CarPart.BONNET, None, 40, 42),  # nothing there
    ]
    score = ev.score_car("t1", gts, _result(preds))
    primary = score.counts["primary"]
    assert (primary.tp, primary.fp, primary.fn) == (1, 2, 2)
    assert primary.precision == pytest.approx(1 / 3)
    assert primary.recall == pytest.approx(1 / 3)
    assert primary.f1 == pytest.approx(2 / 6)
    side_agnostic = score.counts["side_agnostic"]
    assert (side_agnostic.tp, side_agnostic.fp, side_agnostic.fn) == (2, 1, 1)
    assert side_agnostic.f1 == pytest.approx(4 / 6)
    assert score.high.recall == pytest.approx(0.5)  # g1 found, whole-video roof missed
    assert [g.number for g in score.false_neg] == [2, 3]


def test_strict_part_rejects_neighbour_part_that_lenient_accepts() -> None:
    gts = _gt(_gt_row(1, "front_bumper", "left", 10, 12))
    result = _result([_pred(1, CarPart.FRONT_WING, Side.LEFT, 10, 12)])
    score = ev.score_car("t1", gts, result)
    assert score.counts["primary"].tp == 1
    assert score.counts["strict"].tp == 0


def test_time_tolerance_boundary() -> None:
    gts = _gt(_gt_row(1, "bonnet", None, 10, 12))
    near = _result([_pred(1, CarPart.BONNET, None, 12 + ev.TIME_TOL_S - 0.1, 20)])
    far = _result([_pred(1, CarPart.BONNET, None, 12 + ev.TIME_TOL_S + 0.5, 20)])
    assert ev.score_car("t1", gts, near).counts["primary"].tp == 1
    assert ev.score_car("t1", gts, far).counts["primary"].tp == 0


def test_assignment_is_one_to_one_and_optimal_where_greedy_fails() -> None:
    # p1 is the preferred candidate of g1 (lower number) but g2 can only use p1: greedy leaves g2 unmatched.
    gts = _gt(
        _gt_row(1, "front_bumper", "left", 0, 4),
        _gt_row(2, "front_wing", "left", 20, 24),
    )
    preds = [
        _pred(1, CarPart.FRONT_BUMPER, Side.LEFT, 0, 22),
        _pred(2, CarPart.FRONT_BUMPER, Side.LEFT, 0, 4),
    ]
    pairs, adjacency = ev.assign(gts, preds)
    assert pairs == {0: 1, 1: 0}
    assert adjacency[0] == [0, 1] and adjacency[1] == [0]
    assert ev.score_car("t1", gts, _result(preds)).counts["primary"].tp == 2


def test_one_prediction_cannot_match_two_gt_rows_but_covered_recall_counts_both() -> None:
    gts = _gt(
        _gt_row(1, "rear_bumper", "right", 5, 7),
        _gt_row(2, "rear_wing", "right", 5, 7),
    )
    score = ev.score_car("t1", gts, _result([_pred(1, CarPart.REAR_BUMPER, Side.RIGHT, 5, 7)]))
    assert (score.counts["primary"].tp, score.counts["primary"].fn) == (1, 1)
    assert score.covered == 2  # many-to-one: merging is visible here, not in F1


def test_confirmed_precision_family_accuracy_clean_contradictions_and_calls() -> None:
    gts = _gt(_gt_row(1, "bonnet", None, 10, 12, families=("surface",)))
    preds = [
        _pred(1, CarPart.BONNET, None, 10, 12, kind=DamageType.DENT, status=DamageStatus.CONFIRMED),
        _pred(2, CarPart.ROOF, None, 50, 52, status=DamageStatus.CONFIRMED, confidence=0.9),
        _pred(3, CarPart.ROOF, None, 60, 62, status=DamageStatus.PENDING_VERIFICATION, confidence=0.3),
    ]
    result = _result(preds, clean=[_zone(CarPart.BONNET)], calls=7)
    summary = ev.summarize([ev.score_car("t1", gts, result)])
    assert summary["precision_confirmed"] == pytest.approx(0.5)
    assert summary["family_accuracy"] == 0.0  # dent is not a surface-family damage
    assert summary["clean_contradictions"] == 1
    assert summary["calls_per_video"] == 7.0
    buckets = {r["bucket"]: r for r in summary["reliability"]}
    assert buckets["0.70-0.85"]["n"] == 1 and buckets["0.70-0.85"]["precision"] == 1.0
    assert buckets["0.85-1.00"]["precision"] == 0.0
    assert buckets["0.00-0.30"]["n"] == 0 and buckets["0.00-0.30"]["precision"] is None


def test_empty_prediction_scores_zero_recall_not_a_crash() -> None:
    gts = _gt(_gt_row(1, "bonnet", None, 10, 12))
    summary = ev.summarize([ev.score_car("t1", gts, _result([]))])
    assert summary["precision"] is None and summary["recall"] == 0.0 and summary["f1_micro"] == 0.0


def test_split_holds_out_elisenda() -> None:
    gt = {"cars": {"angel": {}, "elisenda": {}, "bea": {}}}
    assert ev.select_cars(gt, "heldout") == ["elisenda"]
    assert ev.select_cars(gt, "tune") == ["angel", "bea"]
    assert ev.select_cars(gt, "all") == ["angel", "bea", "elisenda"]


# ------------------------------------------------------------------------------------------ CLI


def _write_gt_and_preds(tmp_path: Path) -> tuple[Path, Path]:
    gt = {
        "cars": {
            "t1": {"video": "t1.mp4", "items": [_gt_row(1, "bonnet", None, 10, 12, high=True)]},
        }
    }
    gt_path = tmp_path / "gt.json"
    gt_path.write_text(json.dumps(gt), encoding="utf-8")
    pred_dir = tmp_path / "preds"
    pred_dir.mkdir()
    (pred_dir / "t1.json").write_text(
        _result(
            [_pred(1, CarPart.BONNET, None, 10, 12), _pred(2, CarPart.ROOF, None, 30, 31)]
        ).model_dump_json(),
        encoding="utf-8",
    )
    return gt_path, pred_dir


def test_pred_dir_mode_reports_errors_and_appends_row(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, pred_dir = _write_gt_and_preds(tmp_path)
    out = tmp_path / "l5.md"
    args = ["--dataset-dir", str(tmp_path), "--gt", str(gt_path), "--pred-dir", str(pred_dir), "--errors"]
    assert ev.main([*args, "--out", str(out), "--note", "unit"]) == 0
    text = capsys.readouterr().out
    assert "TP 1  FP 1  FN 0" in text
    assert "FP t1" in text and "roof/-" in text
    row = out.read_text(encoding="utf-8").strip()
    assert row.startswith("| ") and row.count("|") == 8 and "F1 0.667" in row


def test_corrupt_prediction_file_exits_2(tmp_path: Path) -> None:
    gt_path, pred_dir = _write_gt_and_preds(tmp_path)
    (pred_dir / "t1.json").write_text("{not json", encoding="utf-8")
    assert ev.main(["--dataset-dir", str(tmp_path), "--gt", str(gt_path), "--pred-dir", str(pred_dir)]) == 2


def test_missing_ground_truth_or_no_input_exits_2(tmp_path: Path) -> None:
    assert (
        ev.main(
            ["--dataset-dir", str(tmp_path), "--gt", str(tmp_path / "none.json"), "--pred-dir", str(tmp_path)]
        )
        == 2
    )
    gt_path, _ = _write_gt_and_preds(tmp_path)
    assert (
        ev.main(["--dataset-dir", str(tmp_path), "--gt", str(gt_path)]) == 2
    )  # neither --pred-dir nor --run


def test_run_mode_saves_predictions_and_survives_an_engine_crash(tmp_path: Path) -> None:
    gt_path, _ = _write_gt_and_preds(tmp_path)

    def crashing(video: Path, *, element_id: str, kind: object) -> WalkaroundResult:
        raise RuntimeError("boom")

    out_dir = tmp_path / "run"
    code = ev.main(
        ["--dataset-dir", str(tmp_path), "--gt", str(gt_path), "--run", "--pred-dir", str(out_dir)],
        analyse=crashing,
    )
    assert code == 0
    saved = WalkaroundResult.model_validate_json((out_dir / "t1.json").read_text(encoding="utf-8"))
    assert saved.status is Status.ERROR and saved.damages == []


def test_cache_only_mode_refuses_a_cache_miss_without_calling_the_provider(tmp_path: Path) -> None:
    from pydantic import BaseModel

    from rodi.llm import CachedVisionClient, ImageInput

    class Out(BaseModel):
        x: int

    provider_calls: list[str] = []

    class Client(CachedVisionClient):
        provider_name = "test"  # type: ignore[assignment]

        def _call_provider(self, *, prompt, images, json_schema):  # type: ignore[no-untyped-def]
            provider_calls.append(prompt)
            raise AssertionError("network must not be reached")

        def _is_transient(self, exc: BaseException) -> bool:
            return False

    client = Client(model="m", cache_dir=tmp_path)
    image = ImageInput(data=b"\xff\xd8abc", mime_type="image/jpeg")
    with ev.cache_only_mode() as stats, pytest.raises(ev.CacheMissError):
        client.generate_structured(prompt="p", images=[image], schema=Out, prompt_version="v1")
    assert stats["misses"] == 1 and provider_calls == []
    assert CachedVisionClient._call_validated.__name__ == "_call_validated"  # patch restored


def _cached_clients(tmp_path: Path):  # type: ignore[no-untyped-def]
    """Two real CachedVisionClient subclasses (own cache dirs); provider calls are recorded, never networked."""
    from pydantic import BaseModel

    from rodi.llm import CachedVisionClient, ImageInput, RawResult

    class Out(BaseModel):
        x: int

    calls: list[str] = []

    def make(name: str):  # type: ignore[no-untyped-def]
        class Client(CachedVisionClient):
            provider_name = name  # type: ignore[assignment]

            def _call_provider(self, *, prompt, images, json_schema):  # type: ignore[no-untyped-def]
                calls.append(name)
                return RawResult(text='{"x": 7}')

            def _is_transient(self, exc: BaseException) -> bool:
                return False

        return Client(model="m", cache_dir=tmp_path / name)

    image = ImageInput(data=b"\xff\xd8abc", mime_type="image/jpeg")
    return make("primary"), make("fallback"), Out, image, calls


def _ask(client, out, image, prompt):  # type: ignore[no-untyped-def]
    return client.generate_structured(prompt=prompt, images=[image], schema=out, prompt_version="v1")


def test_cache_only_primary_miss_is_answered_by_the_cached_fallback(tmp_path: Path) -> None:
    from rodi.llm import FallbackVisionClient

    primary, fallback, out, image, calls = _cached_clients(tmp_path)
    _ask(fallback, out, image, "p")  # warm the fallback cache (stands in for a recorded run)
    calls.clear()
    client = FallbackVisionClient(primary, fallback)
    with ev.cache_only_mode() as stats:
        assert _ask(client, out, image, "p").x == 7
    assert calls == []  # the network stub was never reached
    assert stats["misses"] == 1 and stats["unanswered"] == 0


def test_cache_only_replay_is_order_independent(tmp_path: Path) -> None:
    from rodi.llm import FallbackVisionClient

    primary, fallback, out, image, calls = _cached_clients(tmp_path)
    _ask(primary, out, image, "a")
    _ask(primary, out, image, "c")
    _ask(fallback, out, image, "b")
    calls.clear()
    client = FallbackVisionClient(primary, fallback)
    with ev.cache_only_mode() as stats:
        for prompt in ("a", "b", "c"):  # primary hit, primary miss -> fallback, primary hit again
            assert _ask(client, out, image, prompt).x == 7
            expected = "fallback" if prompt == "b" else "primary"
            assert client.model_id == "m" and client._answerer() is (
                fallback if expected == "fallback" else primary
            )
    assert calls == [] and stats["misses"] == 1  # breaker never tripped: call 3 still used the primary


def test_cache_only_both_miss_is_a_typed_service_error_and_patches_are_restored(tmp_path: Path) -> None:
    from rodi.errors import ExternalServiceError
    from rodi.llm import CachedVisionClient, FallbackVisionClient

    primary, fallback, out, image, calls = _cached_clients(tmp_path)
    client = FallbackVisionClient(primary, fallback)
    orig = (
        CachedVisionClient._call_validated,
        FallbackVisionClient._record_primary_failure,
        FallbackVisionClient.generate_structured,
    )
    with ev.cache_only_mode() as stats, pytest.raises(ExternalServiceError):
        _ask(client, out, image, "zzz")
    assert issubclass(ev.CacheMissError, ExternalServiceError)
    assert not issubclass(ev.CacheMissError, RuntimeError)
    assert stats["unanswered"] == 1 and calls == []
    assert orig == (
        CachedVisionClient._call_validated,
        FallbackVisionClient._record_primary_failure,
        FallbackVisionClient.generate_structured,
    )


def test_cache_only_patches_restored_after_exception() -> None:
    from rodi.llm import FallbackVisionClient

    before = FallbackVisionClient.generate_structured
    with pytest.raises(RuntimeError), ev.cache_only_mode():
        raise RuntimeError("boom")
    assert FallbackVisionClient.generate_structured is before


# ------------------------------------------------------------------------------------------ real data


@pytest.mark.data
def test_real_ground_truth_has_29_items_and_no_plate_field(tmp_path: Path) -> None:
    if not _DATASET.is_dir() or not list(_DATASET.glob("*.txt")):
        pytest.skip("data/dataset is missing")
    gt = gt_mod.build_ground_truth(_DATASET, {})
    counts = {car: len(d["items"]) for car, d in gt["cars"].items()}
    assert counts == {"angel": 2, "bea": 3, "elisenda": 6, "jordi": 10, "sergi": 8}
    assert sum(counts.values()) == 29
    dumped = json.dumps(gt, ensure_ascii=False)
    for txt in _DATASET.glob("*.txt"):  # the plate value of each ficha must not leak (never printed)
        for line in txt.read_text(encoding="utf-8").splitlines():
            if line.lower().startswith("matr") and ":" in line:
                assert line.split(":", 1)[1].strip() not in dumped


def test_allow_miss_lets_only_the_named_schema_go_live(tmp_path: Path) -> None:
    from pydantic import BaseModel

    from rodi.llm import CachedVisionClient, ImageInput, RawResult

    class ConditionRead(BaseModel):
        x: int

    class OtherRead(BaseModel):
        x: int

    provider_calls: list[str] = []

    class Client(CachedVisionClient):
        provider_name = "test"  # type: ignore[assignment]

        def _call_provider(self, *, prompt, images, json_schema):  # type: ignore[no-untyped-def]
            provider_calls.append(prompt)
            return RawResult(text='{"x": 3}')

        def _is_transient(self, exc: BaseException) -> bool:
            return False

    client = Client(model="m", cache_dir=tmp_path)
    image = ImageInput(data=b"\xff\xd8abc", mime_type="image/jpeg")
    with ev.cache_only_mode(["ConditionRead"]) as stats:
        assert (
            client.generate_structured(prompt="p", images=[image], schema=ConditionRead, prompt_version="v").x
            == 3
        )
        with pytest.raises(ev.CacheMissError):
            client.generate_structured(prompt="p", images=[image], schema=OtherRead, prompt_version="v")
    assert provider_calls == ["p"] and stats["live"] == 1 and stats["misses"] == 1


def test_allow_miss_without_cache_only_is_refused(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    gt_path, _ = _write_gt_and_preds(tmp_path)
    code = ev.main(["--dataset-dir", str(tmp_path), "--gt", str(gt_path), "--allow-miss", "ConditionRead"])
    assert code == 2
    assert "--allow-miss needs" in capsys.readouterr().err


def test_select_cars_filters_inside_split_and_rejects_out_of_split_names() -> None:
    gt = {"cars": {"angel": {}, "bea": {}, "elisenda": {}}}
    assert ev.select_cars(gt, "tune", ["bea"]) == ["bea"]
    assert ev.select_cars(gt, "heldout", ["elisenda"]) == ["elisenda"]
    assert ev.select_cars(gt, "tune") == ["angel", "bea"]
    with pytest.raises(ev.EvalInputError):
        ev.select_cars(gt, "tune", ["elisenda"])  # heldout car needs --split heldout
    with pytest.raises(ev.EvalInputError):
        ev.select_cars(gt, "all", ["nobody"])


def test_max_live_stops_at_n_live_calls_then_raises_cache_miss(tmp_path: Path) -> None:
    from pydantic import BaseModel

    from rodi.llm import CachedVisionClient, ImageInput, RawResult

    class ConditionRead(BaseModel):
        x: int

    provider_calls: list[str] = []

    class Client(CachedVisionClient):
        provider_name = "test"  # type: ignore[assignment]

        def _call_provider(self, *, prompt, images, json_schema):  # type: ignore[no-untyped-def]
            provider_calls.append(prompt)
            return RawResult(text='{"x": 3}')

        def _is_transient(self, exc: BaseException) -> bool:
            return False

    client = Client(model="m", cache_dir=tmp_path)
    image = ImageInput(data=b"\xff\xd8abc", mime_type="image/jpeg")
    with ev.cache_only_mode(["ConditionRead"], max_live=1) as stats:
        client.generate_structured(prompt="a", images=[image], schema=ConditionRead, prompt_version="v")
        with pytest.raises(ev.CacheMissError):
            client.generate_structured(prompt="b", images=[image], schema=ConditionRead, prompt_version="v")
    assert provider_calls == ["a"] and stats["live"] == 1 and stats["misses"] == 1


def test_max_live_needs_allow_miss_and_rejects_negative(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, _ = _write_gt_and_preds(tmp_path)
    base = ["--dataset-dir", str(tmp_path), "--gt", str(gt_path)]
    assert ev.main([*base, "--run", "--cache-only", "--max-live", "1"]) == 2
    assert "--max-live needs" in capsys.readouterr().err
    with pytest.raises(SystemExit):
        ev.main([*base, "--max-live", "-1"])


def test_cars_flag_restricts_run_and_unknown_car_exits_2(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    gt_path, pred_dir = _write_gt_and_preds(tmp_path)
    base = ["--dataset-dir", str(tmp_path), "--gt", str(gt_path), "--pred-dir", str(pred_dir)]
    assert ev.main([*base, "--cars", "t1"]) == 0
    assert ev.main([*base, "--cars", "zzz"]) == 2
    assert "not in split" in capsys.readouterr().err
