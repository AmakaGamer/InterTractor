"""Artifacts route: only refs of THIS inspection's walk-around are served; every failure is the same 404."""

from __future__ import annotations

import io
from collections.abc import Callable
from pathlib import Path
from typing import Any

import media
import pytest
from conftest import ClientFactory, wait_job
from fastapi.testclient import TestClient
from PIL import Image

from rodi.api.store import InspectionStore, StoredInspection
from rodi.contracts import ArtifactRef, Evidence, WalkaroundResult, updated

FRAME = "l5/car/frame_01.jpg"
CROP = "l5/car/crop_01.jpg"
HERO = "l5/car/hero.jpg"


def _jpeg(colour: str = "red") -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (32, 24), colour).save(out, format="JPEG")
    return out.getvalue()


def _with_refs(stored: StoredInspection, refs: dict[str, str | None]) -> StoredInspection:
    walk = stored.inspection.walkaround
    assert walk is not None
    first = walk.damages[0]
    evidence = Evidence(timestamp_s=1.0, frame_ref=_ref(refs["frame"]), crop_ref=_opt(refs["crop"]))
    damages = [updated(first, evidence=[evidence]), *walk.damages[1:]]
    hero = Evidence(timestamp_s=0.0, frame_ref=_ref(refs["hero"]))
    new_walk: WalkaroundResult = updated(walk, damages=damages, hero_frame=hero)
    return stored.model_copy(update={"inspection": updated(stored.inspection, walkaround=new_walk)})


def _ref(value: str | None) -> ArtifactRef:
    assert value is not None
    return value


def _opt(value: str | None) -> ArtifactRef | None:
    return value


@pytest.fixture
def root(tmp_path: Path) -> Path:
    base = tmp_path / "out"
    (base / "l5" / "car").mkdir(parents=True)
    (base / "l5" / "car" / "frame_01.jpg").write_bytes(_jpeg("red"))
    (base / "l5" / "car" / "crop_01.jpg").write_bytes(_jpeg("blue"))
    (base / "l5" / "car" / "hero.jpg").write_bytes(_jpeg("green"))
    (base / "l5" / "car" / "unlisted.jpg").write_bytes(_jpeg("black"))
    (base / "l5" / "car" / "note.txt").write_text("x", encoding="utf-8")
    (base / "l5" / "car" / "fake.jpg").write_bytes(b"not a jpeg at all")
    (base / "secret.jpg").write_bytes(_jpeg("white"))
    return base


@pytest.fixture
def setup(make_client: ClientFactory, root: Path) -> Callable[..., tuple[TestClient, str]]:
    def build(extra_refs: dict[str, str | None] | None = None) -> tuple[TestClient, str]:
        client = make_client(artifacts_dir=root)
        insp_id: str = client.post("/inspections", json={}).json()["inspection_id"]
        files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
        queued = client.post(f"/inspections/{insp_id}/walkaround", files=files)
        assert wait_job(client, queued.json()["job_id"])["state"] == "done"
        refs: dict[str, str | None] = {"frame": FRAME, "crop": CROP, "hero": HERO, **(extra_refs or {})}
        store: InspectionStore = client.app.state.store  # type: ignore[attr-defined]
        store.update(insp_id, lambda s: _with_refs(s, refs))
        return client, insp_id

    return build


def _get(client: TestClient, insp: str, ref: str) -> Any:
    return client.get(f"/inspections/{insp}/artifacts/{ref}")


@pytest.mark.parametrize("ref", [FRAME, CROP, HERO])
def test_allowed_refs_are_served_as_jpeg(setup: Callable[..., tuple[TestClient, str]], ref: str) -> None:
    client, insp = setup()
    r = _get(client, insp, ref)
    assert r.status_code == 200
    assert r.headers["content-type"] == "image/jpeg"
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.content.startswith(b"\xff\xd8\xff")


BAD_REFS = [
    "l5/car/unlisted.jpg",  # exists but not in this inspection's allowlist
    "l5/car/missing.jpg",
    "l5/../secret.jpg",
    "/etc/passwd",
    "l5%2f..%2fsecret.jpg",
    "%2e%2e/secret.jpg",
    "l5\\car\\frame_01.jpg",
    "secret.jpg",
    "l5/car/note.txt",
    "l5/car/frame_01.png",
    "l5/car/fake.jpg",
    "mock/frame_01.jpg",
]


@pytest.mark.parametrize("ref", BAD_REFS)
def test_every_failure_is_the_same_404(setup: Callable[..., tuple[TestClient, str]], ref: str) -> None:
    client, insp = setup()
    ok = _get(client, insp, "l5/car/missing.jpg")
    r = _get(client, insp, ref)
    assert r.status_code == 404
    assert r.json() == ok.json()
    assert r.headers.get("content-type", "").startswith("application/json")


def test_unknown_inspection_is_same_404(setup: Callable[..., tuple[TestClient, str]]) -> None:
    client, insp = setup()
    known = _get(client, insp, "l5/car/missing.jpg")
    unknown = _get(client, "zzzz0000", FRAME)
    assert unknown.status_code == 404 and unknown.json() == known.json()


def test_other_inspection_cannot_read_these_refs(setup: Callable[..., tuple[TestClient, str]]) -> None:
    client, _ = setup()
    other: str = client.post("/inspections", json={}).json()["inspection_id"]
    assert _get(client, other, FRAME).status_code == 404  # no walkaround at all
    files = {"file": ("w.mp4", media.mp4_bytes(), "video/mp4")}
    wait_job(client, client.post(f"/inspections/{other}/walkaround", files=files).json()["job_id"])
    assert _get(client, other, FRAME).status_code == 404  # mock walkaround references other refs


def test_symlink_out_of_root_is_404(
    setup: Callable[..., tuple[TestClient, str]], root: Path, tmp_path: Path
) -> None:
    outside = tmp_path / "outside.jpg"
    outside.write_bytes(_jpeg("black"))
    link = root / "l5" / "car" / "link.jpg"
    try:
        link.symlink_to(outside)
    except (OSError, NotImplementedError):
        pytest.skip("symlinks not available on this platform")
    client, insp = setup({"frame": "l5/car/link.jpg"})
    assert _get(client, insp, "l5/car/link.jpg").status_code == 404


def test_oversized_file_is_404(setup: Callable[..., tuple[TestClient, str]], root: Path) -> None:
    big = root / "l5" / "car" / "big.jpg"
    big.write_bytes(b"\xff\xd8\xff" + b"\x00" * (10 * 1024 * 1024 + 1))
    client, insp = setup({"frame": "l5/car/big.jpg"})
    assert _get(client, insp, "l5/car/big.jpg").status_code == 404


def test_artifacts_root_falls_back_to_core_output_dir(
    make_client: ClientFactory, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from rodi.config import get_settings

    monkeypatch.setenv("RODI_OUTPUT_DIR", str(tmp_path / "core_out"))
    get_settings.cache_clear()
    try:
        client = make_client()
        assert client.app.state.artifacts_dir == tmp_path / "core_out"  # type: ignore[attr-defined]
    finally:
        get_settings.cache_clear()
