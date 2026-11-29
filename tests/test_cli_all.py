"""``python -m rodi.cli all`` (D-018): canonical test set, results.csv, score.json, failure isolation."""

from __future__ import annotations

import csv
import json
import shutil
from pathlib import Path

import pytest

from rodi import cli

FIXTURE = Path(__file__).parent / "fixtures" / "testset"


def run_all(
    capsys: pytest.CaptureFixture[str], root: Path, out: Path | None, *extra: str
) -> tuple[int, str, str]:
    argv = ["all", str(root), *extra, *(["--out", str(out)] if out else [])]
    code = cli.main(argv)
    captured = capsys.readouterr()
    return code, captured.out, captured.err


def read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


def test_all_mock_writes_every_level_with_csv_and_mock_score(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, err = run_all(capsys, FIXTURE, tmp_path, "--mock")
    assert code == 0
    for level in ("l1", "l2", "l3"):
        assert (tmp_path / level / "results.csv").is_file()
        assert (tmp_path / level / "summary.json").is_file()
        assert json.loads((tmp_path / level / "score.json").read_text())["mock"] is True
    assert not (tmp_path / "l5").exists()
    assert [json.loads(line)["level"] for line in out.splitlines()] == [1, 1, 1, 2, 2, 3, 3, 3]
    assert "L1 score" in err and "MOCK" in err
    assert json.loads((tmp_path / "summary.json").read_text())["levels"]["l3"]["n_elements"] == 3


def test_all_real_garbage_l1_code_is_refused_and_run_continues(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    code, out, _ = run_all(capsys, FIXTURE, tmp_path)
    assert code == 0
    rows = {r["element_id"]: r for r in read_csv(tmp_path / "l1" / "results.csv")}
    assert rows["codes_001"]["status"] == "ok" and rows["codes_001"]["width_mm"] == "205"
    assert rows["codes_003"]["status"] in ("unmeasurable", "error") and rows["codes_003"]["width_mm"] == ""
    score = json.loads((tmp_path / "l1" / "score.json").read_text())
    assert score["mock"] is False and score["refused"] == ["codes_003"]
    assert score["whole_code_accuracy"] == round(2 / 3, 4)
    assert len(out.splitlines()) == 8  # later levels still ran; every line is JSON
    assert all(json.loads(line) for line in out.splitlines())


def test_all_is_deterministic_apart_from_meta(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    run_all(capsys, FIXTURE, tmp_path / "a", "--mock")
    run_all(capsys, FIXTURE, tmp_path / "b", "--mock")
    for name in ("l1/results.csv", "l3/results.csv", "l1/score.json", "l3/score.json", "summary.json"):
        assert (tmp_path / "a" / name).read_bytes() == (tmp_path / "b" / name).read_bytes()


def test_all_without_out_writes_nothing_and_stdout_is_pure_json(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)
    code, out, err = run_all(capsys, FIXTURE, None, "--mock")
    assert code == 0 and list(tmp_path.iterdir()) == []
    assert all(json.loads(line) for line in out.splitlines())
    assert "score" in err


def test_all_invalid_invocations_exit_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    assert run_all(capsys, tmp_path / "nope", None)[0] == 2
    assert run_all(capsys, tmp_path, None)[0] == 2  # exists but has no lN folder


def test_all_level_without_labels_has_csv_but_no_score(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "set"
    shutil.copytree(FIXTURE / "l1", root / "l1")
    (root / "l1" / "labels.csv").unlink()
    code, _, _ = run_all(capsys, root, tmp_path / "out", "--mock")
    assert code == 0
    assert (tmp_path / "out" / "l1" / "results.csv").is_file()
    assert not (tmp_path / "out" / "l1" / "score.json").exists()


def test_all_one_failing_level_does_not_stop_others(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real = cli.collect_level_dir

    def flaky(level: cli.Level, folder: Path, exclude: Path | None = None) -> list[cli.Element]:
        if level == 2:
            raise RuntimeError("disk exploded")
        return real(level, folder, exclude)

    monkeypatch.setattr(cli, "collect_level_dir", flaky)
    code, _, _ = run_all(capsys, FIXTURE, tmp_path, "--mock")
    summary = json.loads((tmp_path / "summary.json").read_text())["levels"]
    assert code == 0
    assert "RuntimeError" in summary["l2"]["error"] and summary["l3"]["error"] is None


def test_l1_codes_csv_uses_ids_and_skips_bad_header(tmp_path: Path) -> None:
    (tmp_path / "codes.csv").write_text("id,text\nfront,205/55 R16 91V\nrear,\n", encoding="utf-8")
    (tmp_path / "other.csv").write_text("a,b\n1,2\n", encoding="utf-8")
    (tmp_path / "labels.csv").write_text("id,width_mm\nfront,205\n", encoding="utf-8")
    elements = cli.collect_l1_folder(tmp_path)
    assert [(e.element_id, e.text) for e in elements] == [("front", "205/55 R16 91V")]


def test_single_level_run_keeps_d010_output_without_csv(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    assert cli.main(["1", "205/55 R16 91V", "--out", str(tmp_path)]) == 0
    capsys.readouterr()
    assert sorted(p.name for p in tmp_path.iterdir()) == ["code_001.json", "summary.json"]


def test_all_skips_macosx_junk_and_the_out_folder_inside_the_input(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "set"
    shutil.copytree(FIXTURE, root)
    junk = root / "l2" / "__MACOSX"
    junk.mkdir()
    shutil.copy(FIXTURE / "l2" / "sidewall_a.png", junk / "ghost.png")
    (root / "l1" / "Thumbs.db").write_bytes(b"x")
    out = root / "l2" / "results_here"  # a previous run's output inside the input
    out.mkdir()
    shutil.copy(FIXTURE / "l2" / "sidewall_b.png", out / "old.png")
    code, stdout, _ = run_all(capsys, root, out, "--mock")
    ids = [json.loads(line)["element_id"] for line in stdout.splitlines()]
    assert code == 0 and "ghost" not in ids and "old" not in ids
    assert ids.count("sidewall_a") == 1 and len(ids) == 8


def test_l1_folder_isolates_a_broken_file(tmp_path: Path) -> None:
    (tmp_path / "codes.txt").write_text("205/55 R16 91V\n", encoding="utf-8")
    (tmp_path / "ids.csv").write_bytes("id;text\nfr\xe9;195/65 R15 91H\n".encode("cp1252"))
    (tmp_path / "broken.csv").mkdir()  # a directory named like a csv: ignored, never crashes
    elements = cli.collect_l1_folder(tmp_path)
    assert [e.text for e in elements] == ["205/55 R16 91V", "195/65 R15 91H"]


def test_results_csv_has_origin_and_mock_failure_path_uses_flag(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    run_all(capsys, FIXTURE, tmp_path, "--mock")
    assert {r["origin"] for r in read_csv(tmp_path / "l1" / "results.csv")} == {"mock"}

    def boom(*_args: object, **_kwargs: object) -> None:
        raise RuntimeError("scoring exploded")

    monkeypatch.setattr(cli.scoring, "score_level", boom)
    run_all(capsys, FIXTURE, tmp_path / "b", "--mock")
    assert json.loads((tmp_path / "b" / "l1" / "score.json").read_text())["mock"] is True


def test_all_labels_error_is_written_to_score_json_and_stderr(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    root = tmp_path / "set"
    shutil.copytree(FIXTURE / "l1", root / "l1")
    (root / "l1" / "labels.csv").write_text("name,width_mm\ncodes_001,205\n", encoding="utf-8")
    _, _, err = run_all(capsys, root, tmp_path / "out", "--mock")
    assert "LABELS ERROR" in err
    assert "labels_error" in json.loads((tmp_path / "out" / "l1" / "score.json").read_text())


def test_zoned_tyre_folder_is_one_tyre_with_its_three_photos(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    """D-043: ``l3/RL/inner.png|centre.png|outer.png`` -> one element ``RL`` that matches its labels."""
    code, out, _ = run_all(capsys, FIXTURE, tmp_path, "--mock")
    l3 = {d["element_id"]: d for d in map(json.loads, out.splitlines()) if d["level"] == 3}
    assert code == 0 and sorted(l3) == ["FL", "FR", "RL"]
    assert sorted(l3["RL"]["source_files"]) == ["centre.png", "inner.png", "outer.png"]
    score = json.loads((tmp_path / "l3" / "score.json").read_text())
    assert score["n_labelled"] == 9 and score["n_scored"] == 9 and score["id_hint"] is None
