"""Paired check-in/check-out eval harness: layout validation, label parsing, scoring, dry-run. Fake analyser."""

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
    InspectionKind,
    Side,
    Status,
    WalkaroundResult,
)

_PATH = Path(__file__).resolve().parents[2] / "eval" / "l5_diff_eval.py"


def _load() -> ModuleType:
    spec = importlib.util.spec_from_file_location("l5_diff_eval_under_test", _PATH)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


ev = _load()


def _item(damage_id: str, part: CarPart, side: Side | None, *, pending: bool = False) -> DamageItem:
    return DamageItem(
        damage_id=damage_id,
        number=int(damage_id[1:]),
        zone=CarZone(part=part, side=side),
        damage_type=DamageType.SCRATCH,
        description_es="desperfecto",
        confidence=0.8,
        status=DamageStatus.PENDING_VERIFICATION if pending else DamageStatus.CONFIRMED,
    )


def _result(
    element_id: str, kind: InspectionKind, damages: list[DamageItem], clean: list[CarZone]
) -> WalkaroundResult:
    return WalkaroundResult(
        element_id=element_id,
        kind=kind,
        status=Status.OK,
        confidence=0.8,
        damages=damages,
        clean_zones=clean,
        meta={"method": "fake"},
    )


ALL_DOORS_CLEAN = [
    CarZone(part=p, side=s) for p in (CarPart.FRONT_DOOR, CarPart.REAR_DOOR) for s in (Side.LEFT, Side.RIGHT)
]


class FakeAnalyser:
    """check-in: one old scratch on the bonnet; check-out: old scratch + whatever ``new`` holds."""

    def __init__(self, new: list[DamageItem], *, fail_checkout: bool = False) -> None:
        self.new = new
        self.fail_checkout = fail_checkout
        self.calls: list[tuple[str, InspectionKind]] = []

    def __call__(self, video: Path, *, element_id: str, kind: InspectionKind) -> WalkaroundResult:
        self.calls.append((video.name, kind))
        old = _item("d1", CarPart.BONNET, Side.CENTRE)
        if kind is InspectionKind.CHECK_IN:
            return _result(element_id, kind, [old], ALL_DOORS_CLEAN)
        if self.fail_checkout:
            return WalkaroundResult.failed(
                element_id=element_id, status=Status.ERROR, reason="x", method="fake", kind=kind
            )
        return _result(element_id, kind, [old, *self.new], ALL_DOORS_CLEAN)


def _pair(root: Path, name: str = "car1", labels: str | None = "Puerta delantera derecha\n") -> Path:
    folder = root / name
    folder.mkdir(parents=True)
    (folder / "checkin.mp4").write_bytes(b"")
    (folder / "CheckOut.MOV").write_bytes(b"")
    if labels is not None:
        (folder / "new_damages.txt").write_text(labels, encoding="utf-8")
    return folder


def test_planted_damage_found_and_old_damage_not_reported_new(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _pair(tmp_path)
    fake = FakeAnalyser([_item("d2", CarPart.FRONT_DOOR, Side.RIGHT)])
    assert ev.main([str(tmp_path)], analyse=fake) == 0
    out = capsys.readouterr().out
    assert "car1: planted 1/1, false new asserted 0 / hedged 0, matched 1" in out
    assert "planted recall 1.00 (1/1)" in out
    assert [k for _, k in fake.calls] == [InspectionKind.CHECK_IN, InspectionKind.CHECK_OUT]


def test_wrong_side_is_a_miss_and_an_asserted_false_new(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _pair(tmp_path)
    assert ev.main([str(tmp_path)], analyse=FakeAnalyser([_item("d2", CarPart.FRONT_DOOR, Side.LEFT)])) == 0
    assert "car1: planted 0/1, false new asserted 1 / hedged 0" in capsys.readouterr().out


def test_pending_false_new_counts_as_hedged(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pair(tmp_path, labels="")  # nothing planted
    fake = FakeAnalyser([_item("d2", CarPart.REAR_DOOR, Side.LEFT, pending=True)])
    assert ev.main([str(tmp_path)], analyse=fake) == 0
    assert "car1: planted 0/0, false new asserted 0 / hedged 1" in capsys.readouterr().out


def test_one_new_item_satisfies_only_one_planted_line(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _pair(tmp_path, labels="Puerta delantera derecha\nPuerta delantera derecha  # two stickers\n")
    assert ev.main([str(tmp_path)], analyse=FakeAnalyser([_item("d2", CarPart.FRONT_DOOR, Side.RIGHT)])) == 0
    assert "car1: planted 1/2" in capsys.readouterr().out


def test_failed_check_out_is_not_comparable_and_finds_nothing(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    _pair(tmp_path)
    assert ev.main([str(tmp_path)], analyse=FakeAnalyser([], fail_checkout=True)) == 0
    out = capsys.readouterr().out
    assert "planted 0/1" in out and "NOT COMPARABLE" in out


def test_out_dir_gets_three_valid_jsons_per_pair(tmp_path: Path) -> None:
    root = tmp_path / "pairs"
    _pair(root)
    out = tmp_path / "res"
    assert ev.main([str(root), "--out", str(out)], analyse=FakeAnalyser([])) == 0
    names = sorted(p.name for p in (out / "car1").iterdir())
    assert names == ["checkin.json", "checkout.json", "diff.json"]
    assert (
        json.loads((out / "car1" / "diff.json").read_text(encoding="utf-8"))["check_in_element_id"]
        == "car1_checkin"
    )


def test_dry_run_makes_no_calls(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _pair(tmp_path, "car1")
    _pair(tmp_path, "car2", labels="Capó\nRetrovisores (los dos)\n")
    fake = FakeAnalyser([])
    assert ev.main([str(tmp_path), "--dry-run"], analyse=fake) == 0
    assert fake.calls == [] and "ok: 2 pairs, 3 planted damages" in capsys.readouterr().out


@pytest.mark.parametrize(
    ("labels", "needle"),
    [
        (None, "missing new_damages.txt"),
        ("porta davantera dreta\n", "line 1: zone not recognised"),
    ],
    ids=["no_labels", "catalan_zone"],
)
def test_bad_labels_exit_2_with_a_reason(
    tmp_path: Path, capsys: pytest.CaptureFixture[str], labels: str | None, needle: str
) -> None:
    _pair(tmp_path, labels=labels)
    assert ev.main([str(tmp_path), "--dry-run"]) == 2
    assert needle in capsys.readouterr().err


def test_missing_checkout_video_exits_2(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    folder = _pair(tmp_path)
    (folder / "CheckOut.MOV").unlink()
    assert ev.main([str(tmp_path), "--dry-run"]) == 2
    assert "no checkout video" in capsys.readouterr().err


def test_folders_without_videos_are_ignored_and_empty_root_exits_2(tmp_path: Path) -> None:
    (tmp_path / "notes").mkdir()
    assert ev.main([str(tmp_path), "--dry-run"]) == 2
    assert ev.main([str(tmp_path / "missing"), "--dry-run"]) == 2


def test_comment_and_blank_lines_are_skipped() -> None:
    planted = ev.parse_labels("# stickers\n\nCapó  # centre\n", name="car1")
    assert len(planted) == 1 and planted[0][0].part is CarPart.BONNET
