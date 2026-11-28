"""Upload sniffing, caps and storage (offline, tmp_path only)."""

from __future__ import annotations

import asyncio
import re
from pathlib import Path
from typing import Literal

import pytest

from rodi.api.errors import ApiProblem
from rodi.api.settings import ApiSettings
from rodi.api.uploads import MediaType, request_cap_bytes, save_uploads, sniff
from tests.api import media

_MIB = 1024 * 1024


class FakeUpload:
    def __init__(self, data: bytes, filename: str = "x.jpg") -> None:
        self._data = data
        self._pos = 0
        self.filename = filename

    async def read(self, size: int = -1, /) -> bytes:
        end = len(self._data) if size < 0 else self._pos + size
        chunk = self._data[self._pos : end]
        self._pos += len(chunk)
        return chunk


def _save(
    tmp_path: Path,
    files: list[FakeUpload],
    allowed: Literal["image", "video"] = "image",
    max_bytes: int = 1024,
    count: int = 3,
) -> list[Path]:
    return asyncio.run(
        save_uploads(files, allowed=allowed, dest_dir=tmp_path / "up", max_bytes=max_bytes, max_count=count)
    )


def _problem(tmp_path: Path, files: list[FakeUpload], **kwargs: object) -> ApiProblem:
    with pytest.raises(ApiProblem) as exc:
        _save(tmp_path, files, **kwargs)  # type: ignore[arg-type]
    return exc.value


@pytest.mark.parametrize(
    ("data", "expected"),
    [
        (media.jpeg_bytes(), MediaType.JPEG),
        (media.png_bytes(), MediaType.PNG),
        (media.heic_bytes(), MediaType.HEIC),
        (media.mp4_bytes(), MediaType.MP4),
        (media.mov_bytes(), MediaType.MOV),
        (media.mov_atom_bytes(), MediaType.MOV),
        (b"hello world, plain text", None),
        (b"%PDF-1.7\n" + b"0" * 40, None),
        (b"PK\x03\x04" + b"0" * 40, None),
        (media.ftyp(b"avif"), None),
        (b"\xff", None),
        (b"", None),
    ],
)
def test_sniff_table(data: bytes, expected: MediaType | None) -> None:
    assert sniff(data) == expected


def test_truncated_ftyp_header_is_unknown() -> None:
    assert sniff(media.mp4_bytes()[:10]) is None


def test_traversal_filename_is_ignored(tmp_path: Path) -> None:
    saved = _save(tmp_path, [FakeUpload(media.jpeg_bytes(), "../../evil.jpg")])
    assert len(saved) == 1
    assert saved[0].parent == tmp_path / "up"
    assert re.fullmatch(r"[0-9a-f]{32}\.jpg", saved[0].name)
    assert saved[0].read_bytes() == media.jpeg_bytes()


def test_video_saved_with_video_family(tmp_path: Path) -> None:
    saved = _save(tmp_path, [FakeUpload(media.mp4_bytes())], allowed="video", count=1)
    assert saved[0].suffix == ".mp4"


def test_no_files_is_422(tmp_path: Path) -> None:
    err = _problem(tmp_path, [])
    assert (err.status_code, err.code) == (422, "no_files")


def test_four_files_is_422_and_nothing_written(tmp_path: Path) -> None:
    err = _problem(tmp_path, [FakeUpload(media.jpeg_bytes())] * 4)
    assert (err.status_code, err.code) == (422, "too_many_files")
    assert not (tmp_path / "up").exists()


def test_empty_file_is_422_and_batch_deleted(tmp_path: Path) -> None:
    err = _problem(tmp_path, [FakeUpload(media.jpeg_bytes()), FakeUpload(b"")])
    assert (err.status_code, err.code) == (422, "empty_file")
    assert list((tmp_path / "up").iterdir()) == []


@pytest.mark.parametrize("data", [b"just text", b"\xff\xd8", media.ftyp(b"avif"), b"%PDF-1.4" + b"0" * 30])
def test_wrong_or_truncated_magic_with_jpg_name_is_415(tmp_path: Path, data: bytes) -> None:
    err = _problem(tmp_path, [FakeUpload(data, "photo.jpg")])
    assert (err.status_code, err.code) == (415, "unsupported_media")
    assert list((tmp_path / "up").iterdir()) == []


def test_family_mismatch_is_415_both_ways(tmp_path: Path) -> None:
    assert _problem(tmp_path, [FakeUpload(media.jpeg_bytes())], allowed="video", count=1).status_code == 415
    assert _problem(tmp_path, [FakeUpload(media.mp4_bytes())], allowed="image").status_code == 415


def test_cap_plus_one_byte_is_413_and_dir_empty(tmp_path: Path) -> None:
    ok = FakeUpload(media.jpeg_bytes())
    big = FakeUpload(media.jpeg_bytes().ljust(2049, b"\x00"))
    err = _problem(tmp_path, [ok, big], max_bytes=2048)
    assert (err.status_code, err.code) == (413, "too_large")
    assert list((tmp_path / "up").iterdir()) == []


def test_exactly_cap_is_accepted(tmp_path: Path) -> None:
    saved = _save(tmp_path, [FakeUpload(media.jpeg_bytes().ljust(2048, b"\x00"))], max_bytes=2048)
    assert saved[0].stat().st_size == 2048


def test_multi_chunk_file_over_cap_is_413(tmp_path: Path) -> None:
    data = media.jpeg_bytes().ljust(2 * _MIB + 1, b"\x00")
    err = _problem(tmp_path, [FakeUpload(data)], max_bytes=2 * _MIB)
    assert err.status_code == 413
    assert list((tmp_path / "up").iterdir()) == []


def test_request_cap_covers_largest_legit_body() -> None:
    assert request_cap_bytes(ApiSettings(max_image_mb=1, max_video_mb=10)) > 10 * _MIB
    assert request_cap_bytes(ApiSettings(max_image_mb=10, max_video_mb=5)) > 30 * _MIB
