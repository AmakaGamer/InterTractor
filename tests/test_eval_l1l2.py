"""The L1/L2 eval harness: pure metrics with exact numbers, CSV validation, dry-run, CLI exit codes.

Uses a synthetic labels.csv and a fake reader; no images are decoded and nothing leaves the machine.
"""

from __future__ import annotations

import importlib.util
import json
import sys
from collections.abc import Sequence
from pathlib import Path
from types import ModuleType

import pytest

from rodi.contracts import DotCode, Meta, Status, TyreCodeResult, TyreMarking, TyreSpec

_EVAL_PATH = Path(__file__).resolve().parent.parent / "eval" / "l1l2_eval.py"


def _load_eval() -> ModuleType:
    spec = importlib.util.spec_from_file_location("l1l2_eval_under_test", _EVAL_PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses resolves annotations through sys.modules
    spec.loader.exec_module(module)
    return module


ev = _load_eval()

HEADER = (
    "file,tyre_id,split,shot,size_text,vehicle_class,width_mm,aspect_ratio,construction,rim_in,load_index,"
    "load_index_dual,speed_symbol,markings,dot_text,dot_week,dot_year,light,distance,sidewall_side,device,notes"
)
ROW_A = "t1_size_1.jpg,t1,dev,size,205/55R16 91V,,205,55,,16,91,,V,XL,,,,daylight,near,,,"
ROW_B = "t1_dot_1.jpg,t1,dev,dot,,,,,,,,,,,DOT XXXX 1221,12,2021,daylight,near,,,"
ROW_C = "t2_size_1.jpg,t2,held,size,195/65R15 91H,,195,65,,15,91,,H,,,,,indoor,mid,,,"


def _write_labels(tmp_path: Path, rows: Sequence[str], *, touch: bool = True) -> Path:
    labels = tmp_path / "labels.csv"
    labels.write_text("\n".join([HEADER, *rows]) + "\n", encoding="utf-8")
    if touch:
        for row in rows:
            (tmp_path / row.split(",")[0]).write_bytes(b"placeholder")
    return labels


def _result(
    element_id: str,
    *,
    status: Status = Status.OK,
    confidence: float = 0.9,
    transcription: str | None = None,
    calls: int | None = None,
    field_confidence: dict[str, float] | None = None,
    **spec_fields: object,
) -> TyreCodeResult:
    dot_kwargs = {k.removeprefix("dot_"): v for k, v in spec_fields.items() if k.startswith("dot_")}
    spec_kwargs = {k: v for k, v in spec_fields.items() if not k.startswith("dot_")}
    spec = TyreSpec(
        raw=transcription or "x", dot=DotCode(raw="DOT", **dot_kwargs) if dot_kwargs else None, **spec_kwargs
    )
    extra = {"llm_calls": calls} if calls is not None else {}
    return TyreCodeResult(
        level=2,
        element_id=element_id,
        status=status,
        confidence=confidence,
        needs_verification=status is Status.LOW_CONFIDENCE,
        spec=spec,
        transcription=transcription,
        field_confidence=field_confidence or {},
        meta=Meta(method="fake", extra=extra),
    )


class FakeReader:
    """Fixed answers per element id; records calls."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[Path], str]] = []

    def __call__(self, images: Sequence[Path], *, element_id: str, position: object = None) -> TyreCodeResult:
        self.calls.append((list(images), element_id))
        if element_id == "t1_size_1":
            return _result(
                element_id,
                transcription="205/55R16 91V",
                calls=1,
                width_mm=205,
                aspect_ratio=55,
                rim_in=16.0,
                load_index=97,  # wrong, confident
                speed_symbol="V",
                markings=[TyreMarking.XL],
                field_confidence={"width_mm": 0.95, "aspect_ratio": 0.95},
            )
        if element_id == "t1_dot_1":
            return _result(
                element_id,
                status=Status.LOW_CONFIDENCE,
                transcription="DOT XXXX 1222",
                calls=2,
                width_mm=205,  # hallucinated: nothing but the DOT is visible
                dot_week=12,
                dot_year=2022,  # wrong
                field_confidence={"width_mm": 0.5, "dot.year": 0.6},
            )
        raise AssertionError(f"unexpected element {element_id}")


# ------------------------------------------------------------------------------------------ metrics


def test_metrics_on_synthetic_labels_have_exact_values(tmp_path: Path) -> None:
    labels = _write_labels(tmp_path, [ROW_A, ROW_B, ROW_C])
    samples = ev.select_split(ev.load_photo_samples(labels), "dev")
    reader = FakeReader()
    outcomes, counters = ev.evaluate(
        samples, lambda s: reader(list(s.images), element_id=s.element_id), with_cer=True
    )
    m = ev.summarize(outcomes)
    f = m["per_field"]

    assert m["n_samples"] == 2 and counters == {
        "missing_files": 0,
        "skipped_samples": 0,
        "reader_exceptions": 0,
    }
    assert f["width_mm"]["accuracy"] == 1.0 and f["width_mm"]["coverage"] == 1.0
    assert f["width_mm"]["hallucination_rate"] == 1.0  # the DOT photo has no visible size
    assert f["load_index"]["accuracy"] == 0.0
    assert f["dot.week"]["accuracy"] == 1.0 and f["dot.year"]["accuracy"] == 0.0
    assert f["dot.week"]["hallucination_rate"] == 0.0
    assert f["markings"]["accuracy"] == 1.0
    assert m["n_predicted_cells"] == 9 and m["n_confident_wrong"] == 1
    assert m["confident_wrong_rate"] == pytest.approx(1 / 9)
    assert m["full_code_match"] == 0.0
    assert m["cer"] == pytest.approx(1 / 23)
    assert m["abstention_precision"] == 1.0 and m["n_abstained"] == 1
    assert m["status_distribution"] == {"ok": 1, "low_confidence": 1}
    assert m["mean_llm_calls"] == pytest.approx(1.5)
    assert m["calibration"] == {
        "0.50-0.70": {"n": 2, "accuracy": 0.0},
        "0.85-0.95": {"n": 5, "accuracy": pytest.approx(0.8)},
        "0.95-1.00": {"n": 2, "accuracy": 1.0},
    }


def test_levenshtein_and_cer_ignore_case_whitespace_and_order() -> None:
    assert ev.levenshtein("kitten", "sitting") == 3
    assert ev.cer_edits(["205/55R16 91V", "DOT 1221"], "dot 1221 205/55r16 91v") == (0, 19)
    assert ev.cer_edits(["ABCD"], None) == (4, 4)


def test_unreadable_label_counts_as_not_visible() -> None:
    cells = ev.score_cells({"width_mm": ev.UNREADABLE}, {"width_mm": (205, 0.9)})
    cell = next(c for c in cells if c.field == "width_mm")
    assert not cell.visible and cell.predicted and not cell.correct


def test_group_dir_merges_photos_of_one_tyre(tmp_path: Path) -> None:
    labels = _write_labels(tmp_path, [ROW_A, ROW_B])
    (sample,) = ev.load_photo_samples(labels, group="dir")
    assert sample.element_id == "t1" and len(sample.images) == 2
    assert sample.expected["width_mm"] == 205 and sample.expected["dot.year"] == 2021


def test_reader_exception_and_missing_files_are_counted_not_raised(tmp_path: Path) -> None:
    labels = _write_labels(tmp_path, [ROW_A, ROW_B])
    (tmp_path / "t1_dot_1.jpg").unlink()
    samples = ev.load_photo_samples(labels)

    def boom(_: object) -> TyreCodeResult:
        raise RuntimeError("model down")

    outcomes, counters = ev.evaluate(samples, boom, with_cer=True)
    assert counters == {"missing_files": 1, "skipped_samples": 1, "reader_exceptions": 1}
    assert [o.status for o in outcomes] == ["exception"]
    assert ev.summarize(outcomes)["per_field"]["width_mm"]["coverage"] == 0.0


# ------------------------------------------------------------------------------------------ CSV validation


def test_malformed_csv_missing_column_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    bad = tmp_path / "labels.csv"
    bad.write_text("file,tyre_id\nx.jpg,t1\n", encoding="utf-8")
    assert ev.main(["--labels", str(bad), "--dry-run"]) == 2
    assert "missing required columns" in capsys.readouterr().err


@pytest.mark.parametrize(
    "row",
    [
        "x.jpg,t1,dev,size,,,abc,,,,,,,,,,,,,,,",  # width not a number
        "x.jpg,t1,dev,size,,,,,,,,,,BOGUS,,,,,,,,",  # unknown marking
        "x.jpg,t1,dev,sideways,,,,,,,,,,,,,,,,,,",  # bad shot
        "x.jpg,t1,train,size,,,,,,,,,,,,,,,,,,",  # bad split
    ],
)
def test_invalid_cell_values_exit_2(tmp_path: Path, row: str) -> None:
    labels = _write_labels(tmp_path, [row], touch=False)
    assert ev.main(["--labels", str(labels), "--dry-run"]) == 2


def test_same_tyre_in_two_splits_is_rejected_as_leakage(tmp_path: Path) -> None:
    other = ROW_B.replace("t1_dot_1.jpg,t1,dev", "t1_dot_1.jpg,t1,held")
    labels = _write_labels(tmp_path, [ROW_A, other])
    assert ev.main(["--labels", str(labels), "--dry-run"]) == 2


# ------------------------------------------------------------------------------------------ CLI


def test_dry_run_on_missing_folder_exits_0_with_message(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert ev.main(["--labels", str(tmp_path / "nope" / "labels.csv"), "--dry-run"]) == 0
    assert "not found" in capsys.readouterr().out


def test_real_run_without_labels_exits_2(tmp_path: Path) -> None:
    assert ev.main(["--labels", str(tmp_path / "nope.csv")]) == 2


def test_dry_run_reports_missing_images_without_calling_the_reader(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = _write_labels(tmp_path, [ROW_A, ROW_B])
    (tmp_path / "t1_size_1.jpg").unlink()
    reader = FakeReader()
    out = tmp_path / "l2.md"
    assert ev.main(["--labels", str(labels), "--dry-run", "--out", str(out)], reader=reader) == 0
    text = capsys.readouterr().out
    assert "1 image files not found" in text and "t1_size_1.jpg" in text
    assert reader.calls == [] and not out.exists()


def test_run_prints_metrics_appends_row_and_never_prints_label_text(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    labels = _write_labels(tmp_path, [ROW_A, ROW_B, ROW_C])
    out = tmp_path / "exp" / "l2.md"
    reader = FakeReader()
    code = ev.main(
        ["--labels", str(labels), "--split", "dev", "--variant", "overview", "--out", str(out)], reader=reader
    )
    stdout = capsys.readouterr().out
    assert code == 0
    assert [eid for _, eid in reader.calls] == ["t1_size_1", "t1_dot_1"]  # held tyre untouched
    metrics = json.loads(stdout[stdout.index("{") : stdout.rindex("}") + 1])
    assert metrics["n_samples"] == 2
    assert "XXXX" not in stdout
    (row,) = out.read_text(encoding="utf-8").splitlines()
    assert row.startswith("|") and "l2-overview-dev" in row and "XXXX" not in row


def test_l1_mode_scores_text_codes_through_the_parser(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    csv_path = tmp_path / "codes.csv"
    csv_path.write_text(
        "text,tyre_id,split,width_mm,aspect_ratio,rim_in,load_index,speed_symbol,markings,dot_week,dot_year\n"
        "205/55R16 91V,c1,dev,205,55,16,91,V,,,\n"
        "195/65R15 91H,c2,dev,195,65,15,91,H,,,\n",
        encoding="utf-8",
    )
    assert ev.main(["--mode", "l1", "--labels", str(csv_path), "--reference-date", "2026-01-01"]) == 0
    stdout = capsys.readouterr().out
    metrics = json.loads(stdout[stdout.index("{") : stdout.rindex("}") + 1])
    assert metrics["n_samples"] == 2
    assert metrics["per_field"]["width_mm"]["accuracy"] == 1.0
    assert metrics["per_field"]["load_index"]["accuracy"] == 1.0
    assert metrics["full_code_match"] == 1.0


def test_cer_ignores_separators_and_markings_in_pipe_transcription() -> None:
    edits = ev.cer_edits(["205/55R16 91V", "DOT 1221"], "205/55R16 91V | DOT 1221 | M+S XL")
    assert edits == (0, 19)


def test_cer_counts_real_errors_and_missing_segment_per_part() -> None:
    assert ev.cer_edits(["205/55R16 91V", "DOT 1221"], "205/55R16 91Y | DOT 1221") == (1, 19)
    assert ev.cer_edits(["ABCD", "XYZ"], "ABCD | ") == (3, 7)


def test_radial_and_tubeless_are_not_scored_as_markings() -> None:
    assert ev._parse_cell("markings", "RADIAL|TUBELESS", row=2) is None
    assert ev._parse_cell("markings", "xl|tubeless", row=2) == ("XL",)
    res = _result(
        "t",
        status=Status.LOW_CONFIDENCE,
        markings=[TyreMarking.RADIAL, TyreMarking.TUBELESS, TyreMarking.M_S],
        field_confidence={"markings": 0.6},
    )
    assert ev.extract_prediction(res)["markings"][0] == ("M+S",)
