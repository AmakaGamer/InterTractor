"""Artifact resolver: every unsafe or unreadable ref resolves to None; synthetic JPEGs only."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from PIL import Image

from rodi.contracts import Evidence, Meta, Status, WalkaroundResult
from rodi.report import artifacts
from rodi.report.artifacts import allowed_refs, make_image_source, resolve_artifact

GOOD = "l5/car1/frame_001.jpg"


def _jpeg() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), "red").save(buf, "JPEG")
    return buf.getvalue()


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "out"
    (base / "l5" / "car1").mkdir(parents=True)
    (base / "l5" / "car1" / "frame_001.jpg").write_bytes(_jpeg())
    return base


def test_valid_ref_resolves_and_reads(root: Path) -> None:
    path = resolve_artifact(root, GOOD, [GOOD])
    assert path is not None and path.is_file()
    assert make_image_source(root, [GOOD])(GOOD) == _jpeg()


@pytest.mark.parametrize(
    "ref",
    [
        "l5/../secret.jpg",
        "/etc/passwd.jpg",
        "l5\\car1\\frame_001.jpg",
        "l5/%2e%2e/x.jpg",
        "l5/car1/../car1/frame_001.jpg",
        "other/car1/frame_001.jpg",
        "l5/car1/frame_001.png",
        "l5/car1/frame_001.txt",
        "l5/car1/frame_001.json",
        "mock/frame.jpg",
        "l5/car1/missing.jpg",
        "",
        "C:/Windows/x.jpg",
    ],
)
def test_unsafe_or_missing_refs_resolve_to_none(root: Path, ref: str) -> None:
    assert resolve_artifact(root, ref, [ref, GOOD]) is None
    assert make_image_source(root, [ref])(ref) is None


def test_ref_outside_allowlist_is_none(root: Path) -> None:
    assert resolve_artifact(root, GOOD, ["l5/car1/other.jpg"]) is None
    assert resolve_artifact(root, GOOD, []) is None


def test_non_jpeg_bytes_with_jpg_name_is_none(root: Path) -> None:
    (root / "l5" / "car1" / "fake.jpg").write_bytes(b"\x89PNG\r\n\x1a\n" + b"0" * 20)
    assert resolve_artifact(root, "l5/car1/fake.jpg", ["l5/car1/fake.jpg"]) is None


def test_oversized_file_is_none(root: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(artifacts, "MAX_ARTIFACT_BYTES", 10)
    assert resolve_artifact(root, GOOD, [GOOD]) is None


def test_symlink_escaping_root_is_none(root: Path, tmp_path: Path) -> None:
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(_jpeg())
    link = root / "l5" / "car1" / "link.jpg"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not permitted on this system")
    assert resolve_artifact(root, "l5/car1/link.jpg", ["l5/car1/link.jpg"]) is None


def test_missing_root_is_none(tmp_path: Path) -> None:
    assert resolve_artifact(tmp_path / "nope", GOOD, [GOOD]) is None


def test_allowed_refs_collects_hero_frames_and_crops() -> None:
    hero = Evidence(timestamp_s=0.0, frame_ref="l5/c/hero.jpg")
    walk = WalkaroundResult(
        status=Status.OK, confidence=0.5, meta=Meta(method="t"), element_id="w", hero_frame=hero
    )
    assert allowed_refs(walk) == {"l5/c/hero.jpg"}
