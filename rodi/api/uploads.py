"""Upload validation: magic-byte sniffing, size caps, server-generated filenames.

The client filename and Content-Type are never trusted, used or logged.
"""

from __future__ import annotations

import logging
import uuid
from collections.abc import Sequence
from enum import StrEnum
from pathlib import Path
from typing import Literal, Protocol

from rodi.api.errors import ApiProblem
from rodi.api.settings import ApiSettings

logger = logging.getLogger(__name__)

CHUNK_BYTES = 1024 * 1024
# Walk-around is one video; tyre slots take up to 3 photos (plan S3).
MAX_IMAGES_PER_REQUEST = 3
# Multipart boundaries/headers on top of the file bytes (guess, generous).
MULTIPART_OVERHEAD_BYTES = 1024 * 1024
_SNIFF_BYTES = 64
_MIB = 1024 * 1024

_PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
# ISO base media "major brand" lists (ISO/IEC 14496-12 registrations).
# HEIC/HEIF is recognised only to reject it with a clear message: the domain modules (OpenCV) cannot decode it,
# so the app must send JPEG (Android cameras and Flutter's image picker do by default).
_HEIC_BRANDS = frozenset({b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1"})
_MP4_BRANDS = frozenset(
    {b"isom", b"iso2", b"iso3", b"iso4", b"iso5", b"iso6", b"mp41", b"mp42", b"avc1", b"M4V ", b"dash"}
    | {b"3gp4", b"3gp5", b"MSNV"}
)
_QUICKTIME_BRAND = b"qt  "
_MOV_ATOMS = frozenset({b"moov", b"mdat", b"wide", b"free", b"skip"})


class MediaType(StrEnum):
    """Accepted media kinds; the value is the stored file extension."""

    JPEG = "jpg"
    PNG = "png"
    MP4 = "mp4"
    MOV = "mov"

    @property
    def family(self) -> Literal["image", "video"]:
        return "video" if self in (MediaType.MP4, MediaType.MOV) else "image"


class UploadLike(Protocol):
    """The subset of ``starlette.datastructures.UploadFile`` used here."""

    async def read(self, size: int = -1, /) -> bytes: ...


def is_heic(head: bytes) -> bool:
    """True for a HEIC/HEIF image (detected only to reject it with a specific message)."""
    return len(head) >= 12 and head[4:8] == b"ftyp" and head[8:12] in _HEIC_BRANDS


def sniff(head: bytes) -> MediaType | None:
    """Return the media type from the first bytes of a file, or None if unknown or truncated."""
    if head.startswith(b"\xff\xd8\xff"):
        return MediaType.JPEG
    if head.startswith(_PNG_SIGNATURE):
        return MediaType.PNG
    if len(head) < 12:
        return None
    if head[4:8] == b"ftyp":
        brand = head[8:12]
        if brand in _MP4_BRANDS:
            return MediaType.MP4
        if brand == _QUICKTIME_BRAND:
            return MediaType.MOV
        return None
    if head[4:8] in _MOV_ATOMS:
        return MediaType.MOV
    return None


def request_cap_bytes(settings: ApiSettings) -> int:
    """Largest legitimate request body in bytes (3 images or 1 video, plus multipart overhead)."""
    image_bytes = MAX_IMAGES_PER_REQUEST * settings.max_image_mb * _MIB
    video_bytes = settings.max_video_mb * _MIB
    return max(image_bytes, video_bytes) + MULTIPART_OVERHEAD_BYTES


async def _save_one(
    upload: UploadLike,
    dest_dir: Path,
    allowed: Literal["image", "video"],
    max_bytes: int,
    created: list[Path],
) -> Path:
    first = await upload.read(CHUNK_BYTES)
    if not first:
        raise ApiProblem(422, "empty_file", "An uploaded file is empty")
    if is_heic(first[:_SNIFF_BYTES]):
        raise ApiProblem(415, "unsupported_media", "HEIC images are not supported: send JPEG or PNG")
    media = sniff(first[:_SNIFF_BYTES])
    if media is None or media.family != allowed:
        raise ApiProblem(415, "unsupported_media", f"Expected a {allowed} file in a supported format")
    final = dest_dir / f"{uuid.uuid4().hex}.{media.value}"
    part = final.with_name(final.name + ".part")
    created.append(part)
    total_bytes = 0
    chunk = first
    with part.open("wb") as out:
        while chunk:
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise ApiProblem(413, "too_large", f"File exceeds the {max_bytes // _MIB} MiB limit")
            out.write(chunk)
            chunk = await upload.read(CHUNK_BYTES)
    part.rename(final)
    created.remove(part)
    created.append(final)
    return final


async def save_uploads(
    files: Sequence[UploadLike],
    *,
    allowed: Literal["image", "video"],
    dest_dir: Path,
    max_bytes: int,
    max_count: int,
) -> list[Path]:
    """Validate and store uploads under ``dest_dir`` with server-generated names (each file <= ``max_bytes``).

    Raises ``ApiProblem`` (422/413/415); on any failure every file of the batch is deleted.
    """
    if not files:
        raise ApiProblem(422, "no_files", "No file was uploaded")
    if len(files) > max_count:
        raise ApiProblem(422, "too_many_files", f"At most {max_count} file(s) allowed")
    dest_dir.mkdir(parents=True, exist_ok=True)
    created: list[Path] = []
    saved: list[Path] = []
    try:
        for upload in files:
            saved.append(await _save_one(upload, dest_dir, allowed, max_bytes, created))
    except BaseException:
        for path in created:
            path.unlink(missing_ok=True)
        raise
    return saved
