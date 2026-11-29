"""Evidence crops and artefact writing (synthetic images only)."""

from __future__ import annotations

import os
from pathlib import Path

import cv2
import numpy as np
import pytest

from rodi.contracts import BBox, Evidence, FlagCode
from rodi.damage.evidence import (
    PAD_COLOUR_BGR,
    ArtifactWriter,
    build_evidence,
    choose_hero,
    crop_box,
    draw_box_view,
    make_crop,
    sanitise_element_id,
    upscale_for_verify,
)
from rodi.damage.frames import SelectedFrame

SHA = "ab" * 32
W, H = 400, 300


def _img() -> np.ndarray:
    rng = np.random.default_rng(1)
    return rng.integers(0, 256, (H, W, 3), dtype=np.uint8)


def _frame(index: int = 0, t_s: float = 12.3, sharp: float = 50.0) -> SelectedFrame:
    ok, buf = cv2.imencode(".jpg", _img())
    assert ok
    return SelectedFrame(index, t_s, sharp, 1.0, 0, bytes(buf.tobytes()), W, H)


def test_crop_is_square_centred_and_2_5x() -> None:
    bbox = BBox(x=0.4, y=0.4, w=0.2, h=0.1)  # 80x30 px, centre (200,150)
    x0, y0, side = crop_box(bbox, W, H)
    assert side == 200
    assert (x0 + side / 2, y0 + side / 2) == (200, 135)


def test_tiny_bbox_gets_min_crop() -> None:
    _, _, side = crop_box(BBox(x=0.5, y=0.5, w=0.01, h=0.01), W, H)
    assert side == 90  # 30% of the 300 px short side


def test_corner_bbox_centre_preserved_after_padding() -> None:
    img = np.zeros((H, W, 3), dtype=np.uint8)
    img[0:30, 0:40] = (10, 200, 30)  # bbox area, top-left corner
    bbox = BBox(x=0.0, y=0.0, w=0.1, h=0.1)  # 40x30 px
    crop = make_crop(img, bbox)
    side = crop.shape[0]
    assert crop.shape == (side, side, 3)
    cx, cy = 20, 15
    x0, y0, _ = crop_box(bbox, W, H)
    assert tuple(crop[cy - y0, cx - x0]) == (10, 200, 30)
    assert x0 + side / 2 == pytest.approx(cx, abs=0.5)
    assert y0 + side / 2 == pytest.approx(cy, abs=0.5)
    assert tuple(crop[0, 0]) == PAD_COLOUR_BGR  # outside the frame: flat grey, never smeared edge pixels


def test_padding_outside_the_frame_has_no_streaks() -> None:
    rng = np.random.default_rng(0)
    img = rng.integers(0, 255, size=(H, W, 3), dtype=np.uint8)  # busy edges would smear if replicated
    crop = make_crop(img, BBox(x=0.95, y=0.9, w=0.05, h=0.1))
    x0, y0, side = crop_box(BBox(x=0.95, y=0.9, w=0.05, h=0.1), W, H)
    outside = crop[:, W - x0 :] if x0 + side > W else crop[H - y0 :, :]
    assert outside.size and np.all(outside == PAD_COLOUR_BGR)


def test_bbox_at_far_corner() -> None:
    bbox = BBox(x=0.9, y=0.9, w=0.1, h=0.1)
    crop = make_crop(_img(), bbox)
    assert crop.shape[0] == crop.shape[1] == crop_box(bbox, W, H)[2]


def test_upscale_and_box_view() -> None:
    small = make_crop(_img(), BBox(x=0.4, y=0.4, w=0.1, h=0.1))
    assert max(upscale_for_verify(small).shape[:2]) == 768
    data = draw_box_view(_img(), BBox(x=0.1, y=0.1, w=0.2, h=0.2))
    assert data[:2] == b"\xff\xd8"


@pytest.mark.parametrize("raw", ["../x", "a/b", "my file", "", "..", "/etc/passwd", "ok_id-1"])
def test_element_id_sanitised(raw: str, tmp_path: Path) -> None:
    safe = sanitise_element_id(raw)
    assert safe == sanitise_element_id(raw)
    assert safe and "/" not in safe and ".." not in safe and safe[0].isalnum()
    ref, flags = ArtifactWriter(tmp_path, raw, SHA).write_hero(_frame())
    assert ref is not None and not flags
    assert (tmp_path / ref).resolve().is_relative_to(tmp_path.resolve())
    assert sanitise_element_id("a/b") != sanitise_element_id("a b")


def test_build_evidence_writes_valid_refs(tmp_path: Path) -> None:
    writer = ArtifactWriter(tmp_path, "car1", SHA)
    ev, flags = build_evidence(_frame(), BBox(x=0.3, y=0.3, w=0.1, h=0.1), writer, "d01_1")
    assert ev is not None and not flags
    Evidence.model_validate(ev.model_dump())
    assert ev.frame_ref == "l5/car1/abababababab/frames/t0012.30.jpg"
    assert ev.crop_ref == "l5/car1/abababababab/crops/d01_1.jpg"
    for ref in (ev.frame_ref, ev.crop_ref):
        assert ".." not in ref.split("/")
        assert (tmp_path / ref).is_file()
    assert not list(tmp_path.rglob("*.tmp"))


def test_idempotent(tmp_path: Path) -> None:
    writer = ArtifactWriter(tmp_path, "car1", SHA)
    f = _frame()
    r1, _ = writer.write_frame(f)
    assert r1 is not None
    first = (tmp_path / r1).read_bytes()
    r2, _ = writer.write_frame(f)
    assert r1 == r2 and (tmp_path / r2).read_bytes() == first


def test_file_in_place_of_dir_gives_flag(tmp_path: Path) -> None:
    (tmp_path / "l5").write_text("not a dir")
    ev, flags = build_evidence(
        _frame(), BBox(x=0.3, y=0.3, w=0.1, h=0.1), ArtifactWriter(tmp_path, "car1", SHA), "d01_1"
    )
    assert ev is None
    assert [f.code for f in flags] == [FlagCode.OTHER]
    assert flags[0].message == "no se pudo guardar la evidencia"


@pytest.mark.skipif(os.geteuid() == 0, reason="root ignores permissions")
def test_readonly_dir_gives_flag(tmp_path: Path) -> None:
    ro = tmp_path / "ro"
    ro.mkdir()
    ro.chmod(0o500)
    try:
        ref, flags = ArtifactWriter(ro, "car1", SHA).write_hero(_frame())
    finally:
        ro.chmod(0o700)
    assert ref is None and flags[0].code == FlagCode.OTHER


def test_bad_name_rejected_not_raised(tmp_path: Path) -> None:
    ref, flags = ArtifactWriter(tmp_path, "car1", SHA).write_crop("../evil", _img())
    assert ref is None and flags


def test_choose_hero() -> None:
    a, b, c = _frame(0, sharp=10), _frame(1, sharp=90), _frame(2, sharp=90)
    assert choose_hero([(a, 0.9), (b, 0.5)]) is a
    assert choose_hero([(b, 0.5), (c, 0.5)]) is b  # tie -> equal sharpness -> earlier index
    assert choose_hero([(a, 0.5), (b, 0.5)]) is b  # tie -> sharper
    assert choose_hero([(a, float("nan"))]) is None
    assert choose_hero([]) is None
