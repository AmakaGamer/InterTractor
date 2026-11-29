"""Evidence crops and artefact files for the L5 walk-around (plan A-l5-engine, step S6).

Images saved as evidence are clean (no drawings; the app draws the numbered circle). Only the verify-stage input
(``draw_box_view``) has a box drawn on it, and it is never saved. Artefact refs are relative to ``Settings.output_dir``:
``l5/<element_id>/<sha12>/{frames,crops}/<name>.jpg`` and ``.../hero.jpg``. Write failures never raise: they yield
``None`` plus a flag so the report still renders without the picture.
"""

from __future__ import annotations

import hashlib
import logging
import math
import os
import re
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray
from pydantic import TypeAdapter

from rodi.contracts import ArtifactRef, BBox, Evidence, Flag, FlagCode
from rodi.damage.frames import SelectedFrame, decode_jpeg
from rodi.errors import InputQualityError

logger = logging.getLogger(__name__)

BgrImage = NDArray[Any]

JPEG_QUALITY = 90  # visually clean evidence at ~1/3 the size of lossless; plan uses 92 for frames, 90 is enough for crops
CROP_SIDE_FACTOR = (
    2.5  # plan section 6: damage bbox occupies the central 1/2.5 of the crop (the app relies on it)
)
CROP_MIN_SHORT_SIDE_SHARE = 0.30  # plan: tiny boxes still get >= 30% of the frame's short side as context
VERIFY_LONG_SIDE_PX = 768  # plan: the verify call sees the crop at 768 px long side
BOX_COLOUR_BGR = (0, 0, 255)
PAD_COLOUR_BGR = (128, 128, 128)  # crop area outside the frame: flat neutral grey, clearly "no image here"
BOX_THICKNESS_PX = 3
MAX_ID_LEN = 64
WRITE_FAILED_MESSAGE = "no se pudo guardar la evidencia"

_UNSAFE = re.compile(r"[^A-Za-z0-9_-]")
_SAFE_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
_REF_ADAPTER: TypeAdapter[str] = TypeAdapter(ArtifactRef)


def sanitise_element_id(element_id: str) -> str:
    """Deterministic, filesystem-safe id (``[A-Za-z0-9_-]``, starts alphanumeric). Changed ids get a hash suffix."""
    cleaned = _UNSAFE.sub("_", element_id).strip("_-")[:MAX_ID_LEN] or "element"
    if cleaned == element_id:
        return cleaned
    digest = hashlib.sha1(element_id.encode("utf-8"), usedforsecurity=False).hexdigest()[:6]
    return f"{cleaned[: MAX_ID_LEN - 7]}-{digest}"


def crop_box(bbox: BBox, width_px: int, height_px: int) -> tuple[int, int, int]:
    """Square crop ``(x0, y0, side_px)`` centred on the bbox centre; may extend past the frame (pad when cropping)."""
    cx = (bbox.x + bbox.w / 2) * width_px
    cy = (bbox.y + bbox.h / 2) * height_px
    bbox_max_px = max(bbox.w * width_px, bbox.h * height_px)
    side = max(CROP_SIDE_FACTOR * bbox_max_px, CROP_MIN_SHORT_SIDE_SHARE * min(width_px, height_px))
    side_px = max(2, math.ceil(side))
    return round(cx - side_px / 2), round(cy - side_px / 2), side_px


def make_crop(img: BgrImage, bbox: BBox) -> BgrImage:
    """Crop per ``crop_box``; outside the frame is flat neutral grey, so the bbox centre stays the crop centre.

    Edge replication smeared the border pixels into streaks (reported by C on the evidence sheet).
    """
    height_px, width_px = img.shape[:2]
    x0, y0, side = crop_box(bbox, width_px, height_px)
    pad_l, pad_t = max(0, -x0), max(0, -y0)
    pad_r, pad_b = max(0, x0 + side - width_px), max(0, y0 + side - height_px)
    if pad_l or pad_t or pad_r or pad_b:
        img = cv2.copyMakeBorder(img, pad_t, pad_b, pad_l, pad_r, cv2.BORDER_CONSTANT, value=PAD_COLOUR_BGR)
    out: BgrImage = img[y0 + pad_t : y0 + pad_t + side, x0 + pad_l : x0 + pad_l + side]
    return np.ascontiguousarray(out)


def upscale_for_verify(img: BgrImage, long_side_px: int = VERIFY_LONG_SIDE_PX) -> BgrImage:
    """Resize so the long side is ``long_side_px`` (cubic up, area down)."""
    height_px, width_px = img.shape[:2]
    scale = long_side_px / max(height_px, width_px)
    if scale == 1.0:
        return img
    interp = cv2.INTER_CUBIC if scale > 1.0 else cv2.INTER_AREA
    out: BgrImage = cv2.resize(
        img, (max(1, round(width_px * scale)), max(1, round(height_px * scale))), interpolation=interp
    )
    return out


def encode_jpeg(img: BgrImage) -> bytes:
    ok, buf = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise InputQualityError("An evidence image could not be encoded.")
    return bytes(buf.tobytes())


def draw_box_view(img: BgrImage, bbox: BBox) -> bytes:
    """JPEG of ``img`` with the bbox outlined. Verify-call input only; never stored as evidence."""
    height_px, width_px = img.shape[:2]
    canvas = img.copy()
    p1 = (round(bbox.x * width_px), round(bbox.y * height_px))
    p2 = (round((bbox.x + bbox.w) * width_px), round((bbox.y + bbox.h) * height_px))
    cv2.rectangle(canvas, p1, p2, BOX_COLOUR_BGR, BOX_THICKNESS_PX)
    return encode_jpeg(canvas)


def choose_hero(candidates: Sequence[tuple[SelectedFrame, float]]) -> SelectedFrame | None:
    """Best full-car view: highest score; ties -> sharper, then earlier. Non-finite scores are ignored."""
    valid = [(f, s) for f, s in candidates if math.isfinite(s)]
    if not valid:
        return None
    return max(valid, key=lambda fs: (fs[1], fs[0].sharpness, -fs[0].index))[0]


def _failure_flag() -> Flag:
    return Flag(code=FlagCode.OTHER, message=WRITE_FAILED_MESSAGE)


class ArtifactWriter:
    """Writes JPEGs atomically under ``output_dir/l5/<element>/<sha12>/`` and returns validated relative refs."""

    def __init__(self, output_dir: Path, element_id: str, video_sha256: str) -> None:
        sha12 = re.sub(r"[^0-9a-f]", "", video_sha256.lower())[:12] or "unknown"
        self._root = Path(output_dir)
        self._prefix = f"l5/{sanitise_element_id(element_id)}/{sha12}"

    def write_frame(self, frame: SelectedFrame) -> tuple[str | None, list[Flag]]:
        return self._write(f"frames/t{frame.t_s:07.2f}.jpg", frame.jpeg)

    def write_crop(self, name: str, img: BgrImage) -> tuple[str | None, list[Flag]]:
        try:
            data = encode_jpeg(img)
        except (InputQualityError, cv2.error):
            return None, [_failure_flag()]
        return self._write(f"crops/{name}.jpg", data)

    def write_hero(self, frame: SelectedFrame) -> tuple[str | None, list[Flag]]:
        return self._write("hero.jpg", frame.jpeg)

    def _write(self, rel_in_prefix: str, data: bytes) -> tuple[str | None, list[Flag]]:
        ref = f"{self._prefix}/{rel_in_prefix}"
        tmp: Path | None = None
        try:
            if not _SAFE_NAME.match(Path(rel_in_prefix).name.removesuffix(".jpg") + ".jpg"):
                raise ValueError("unsafe artefact name")
            _REF_ADAPTER.validate_python(ref)
            root = self._root.resolve()
            target = (root / ref).resolve()
            if not target.is_relative_to(root):
                raise ValueError("artefact path escapes the output dir")
            target.parent.mkdir(parents=True, exist_ok=True)
            tmp = target.with_name(f".{target.name}.{os.getpid()}.tmp")
            tmp.write_bytes(data)
            tmp.replace(target)  # atomic, same as os.replace
            return ref, []
        except (OSError, ValueError) as exc:
            logger.warning("evidence write failed (%s)", type(exc).__name__)
            if tmp is not None:
                tmp.unlink(missing_ok=True)
            return None, [_failure_flag()]


def build_evidence(
    frame: SelectedFrame, bbox: BBox | None, writer: ArtifactWriter, name: str
) -> tuple[Evidence | None, list[Flag]]:
    """Save the frame and its crop; ``None`` when the frame itself cannot be stored (crop-only failure keeps it).

    ``bbox=None`` (the damage could not be located in this frame): frame only, no crop, no box to circle.
    """
    frame_ref, flags = writer.write_frame(frame)
    if frame_ref is None:
        return None, flags
    if bbox is None:
        return Evidence(timestamp_s=frame.t_s, frame_ref=frame_ref, sharpness=frame.sharpness), flags
    crop_ref: str | None = None
    try:
        crop_ref, crop_flags = writer.write_crop(name, make_crop(decode_jpeg(frame), bbox))
    except (InputQualityError, cv2.error):
        crop_flags = [_failure_flag()]
    flags.extend(crop_flags)
    evidence = Evidence(
        timestamp_s=frame.t_s,
        frame_ref=frame_ref,
        bbox=bbox,
        crop_ref=crop_ref,
        sharpness=frame.sharpness,
    )
    return evidence, flags
