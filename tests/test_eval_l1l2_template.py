"""labels.csv skeleton generator: layouts, per-tyre split, never fills label cells, accepted by the eval."""

from __future__ import annotations

import csv
import importlib.util
import sys
from pathlib import Path
from types import ModuleType

import pytest

_EVAL_DIR = Path(__file__).resolve().parent.parent / "eval"


def _load(name: str) -> ModuleType:
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", _EVAL_DIR / f"{name}.py")
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module  # dataclasses look their module up here
    spec.loader.exec_module(module)
    return module


tpl = _load("l1l2_labels_template")
ev = _load("l1l2_eval")

LABEL_CELLS = (
    "size_text",
    "width_mm",
    "rim_in",
    "load_index",
    "speed_symbol",
    "markings",
    "dot_text",
    "dot_week",
)


def _touch(root: Path, *names: str) -> None:
    for name in names:
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"not decoded")  # the generator reads names only


def _read(root: Path) -> list[dict[str, str]]:
    with (root / "labels.csv").open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


def test_folder_layout_gets_one_row_per_photo_with_shot_hints(tmp_path: Path) -> None:
    _touch(
        tmp_path, "t01/size.jpg", "t01/dot.jpg", "t01/both.jpg", "t01/torch.jpg", "t01/far.JPG", "t01/bad.png"
    )
    assert tpl.main([str(tmp_path)]) == 0
    by_file = {r["file"]: r for r in _read(tmp_path)}
    assert set(by_file) == {
        "t01/size.jpg",
        "t01/dot.jpg",
        "t01/both.jpg",
        "t01/torch.jpg",
        "t01/far.JPG",
        "t01/bad.png",
    }
    assert by_file["t01/size.jpg"]["shot"] == "size" and by_file["t01/size.jpg"]["distance"] == "near"
    assert by_file["t01/torch.jpg"]["light"] == "torch_grazing"
    assert by_file["t01/far.JPG"]["shot"] == "wide" and by_file["t01/far.JPG"]["distance"] == "far"
    assert by_file["t01/bad.png"]["notes"] == "deliberately bad shot"
    assert all(r["tyre_id"] == "t01" for r in by_file.values())


def test_flat_layout_is_understood(tmp_path: Path) -> None:
    _touch(tmp_path, "t07_size_1.jpg", "t07_dot_1.jpg", "t08_both.jpg")
    assert tpl.main([str(tmp_path)]) == 0
    rows = _read(tmp_path)
    assert [(r["file"], r["tyre_id"], r["shot"]) for r in rows] == [
        ("t07_dot_1.jpg", "t07", "dot"),
        ("t07_size_1.jpg", "t07", "size"),
        ("t08_both.jpg", "t08", "both"),
    ]


def test_label_cells_are_never_filled(tmp_path: Path) -> None:
    _touch(tmp_path, "t01/size.jpg", "t01/dot.jpg")
    tpl.main([str(tmp_path)])
    assert all(r[c] == "" for r in _read(tmp_path) for c in LABEL_CELLS)


def test_split_is_per_tyre_and_about_one_third_held(tmp_path: Path) -> None:
    _touch(tmp_path, *(f"t{i:02d}/{shot}.jpg" for i in range(1, 16) for shot in ("size", "dot", "both")))
    tpl.main([str(tmp_path)])
    rows = _read(tmp_path)
    per_tyre: dict[str, set[str]] = {}
    for r in rows:
        per_tyre.setdefault(r["tyre_id"], set()).add(r["split"])
    assert all(len(s) == 1 for s in per_tyre.values())
    assert sum("held" in s for s in per_tyre.values()) == 5


def test_template_is_accepted_by_the_eval_validator(tmp_path: Path) -> None:
    _touch(
        tmp_path, *(f"t{i:02d}/{shot}.jpg" for i in range(1, 4) for shot in ("size", "dot", "both", "far"))
    )
    tpl.main([str(tmp_path)])
    samples = ev.load_photo_samples(tmp_path / "labels.csv")
    assert len(samples) == 12


def test_unknown_shot_name_leaves_shot_blank_with_a_reminder(tmp_path: Path) -> None:
    _touch(tmp_path, "t01/closeup.jpg")
    tpl.main([str(tmp_path)])
    (row,) = _read(tmp_path)
    assert row["shot"] == "" and "unknown shot 'closeup'" in row["notes"]


def test_non_images_and_deep_paths_are_ignored(tmp_path: Path) -> None:
    _touch(tmp_path, "t01/size.jpg", "t01/notes.txt", "t01/extra/deep.jpg", "README.md")
    tpl.main([str(tmp_path)])
    assert [r["file"] for r in _read(tmp_path)] == ["t01/size.jpg"]


def test_existing_labels_are_not_overwritten_without_force(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _touch(tmp_path, "t01/size.jpg")
    (tmp_path / "labels.csv").write_text("my hand-typed labels", encoding="utf-8")
    assert tpl.main([str(tmp_path)]) == 2
    assert (tmp_path / "labels.csv").read_text(encoding="utf-8") == "my hand-typed labels"
    assert "--force" in capsys.readouterr().err
    assert tpl.main([str(tmp_path), "--force"]) == 0


@pytest.mark.parametrize("make_folder", [False, True])
def test_missing_folder_or_no_photos_exits_2(tmp_path: Path, make_folder: bool) -> None:
    folder = tmp_path / "sidewall"
    if make_folder:
        folder.mkdir()
    assert tpl.main([str(folder)]) == 2
