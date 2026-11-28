"""Video gate and frame selection for the L5 walk-around (plan A-l5-engine, step S2).

``probe_video`` rejects unusable uploads with a human reason; ``select_frames`` streams the video once (never holding
more than one decoded frame plus the current window's best) and keeps the sharpest frame per time window as JPEG
bytes. Absolute sharpness differs ~20x between videos (plan section 0), so the blur gate is relative to the median.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from numpy.typing import NDArray

from rodi.config import get_settings
from rodi.contracts import Flag, FlagCode
from rodi.errors import InputQualityError

logger = logging.getLogger(__name__)

# Thresholds. "plan" = .work/plans/A-l5-engine.md sections 0/1/3 (measured on the 5 RODI videos); "guess" = untested.
SAMPLE_INTERVAL_S = 1.0  # plan: ~1 fps gives 2-3 frames per 1-8 s damage window
MAX_FRAMES = 81  # plan: bounds VLM cost and memory (<= ~12 MB of JPEG)
BLUR_REL_MIN = 0.35  # plan: drop frames below 0.35 x video median Laplacian variance
BLURRY_FLAG_SHARE = 0.20  # plan: flag `blurry` if > 20% of windows dropped as blurry
DEDUP_MAX_HAMMING = 6  # plan: dHash <= 6 bits => near duplicate (measured 5-20% at 2 fps)
ANALYSIS_LONG_EDGE_PX = 480  # plan: metrics on a 480 px grey copy
JPEG_QUALITY = 92  # plan
MIN_DURATION_S = 5.0  # plan section 3: shorter => unmeasurable
MIN_SHORT_SIDE_PX = 320  # plan section 3
MIN_USABLE_FRAMES = 8  # plan section 3
DARK_MEAN_GREY = 40.0  # guess: mean grey (0-255) below this = underexposed frame
BRIGHT_MEAN_GREY = 215.0  # guess: mean grey above this = overexposed frame
EXPOSURE_FLAG_SHARE = 0.20  # guess: flag if more than 20% of frames are dark/bright
_BYTES_PER_MB = 1024 * 1024
_DHASH_W, _DHASH_H = 9, 8

GrayImage = NDArray[Any]
BgrImage = NDArray[Any]


@dataclass(frozen=True)
class VideoProbe:
    path: Path
    fps: float
    width_px: int
    height_px: int
    frame_count: int
    duration_s: float
    size_bytes: int


@dataclass(frozen=True)
class SelectedFrame:
    index: int
    t_s: float
    sharpness: float  # Laplacian variance on the 480 px grey copy
    rel_sharpness: float  # sharpness / video median
    dhash: int  # 64-bit
    jpeg: bytes
    width_px: int
    height_px: int


@dataclass(frozen=True)
class QualityReport:
    flags: tuple[Flag, ...]
    frames_total: int
    windows_total: int
    dropped_blurry: int
    dropped_duplicate: int
    dark_frames: int
    bright_frames: int


@dataclass(frozen=True)
class FrameSelection:
    probe: VideoProbe
    frames: tuple[SelectedFrame, ...]
    interval_s: float
    quality: QualityReport


@dataclass
class _Candidate:
    index: int
    t_s: float
    sharpness: float
    dhash: int
    width_px: int
    height_px: int
    jpeg: bytes = b""


@contextmanager
def _open(path: Path) -> Iterator[cv2.VideoCapture]:
    cap = cv2.VideoCapture(str(path))
    try:
        yield cap
    finally:
        cap.release()


def probe_video(path: Path | str, *, max_upload_mb: int | None = None) -> VideoProbe:
    """Open the video and check the input gate. Raises ``InputQualityError`` with a human reason."""
    p = Path(path)
    try:
        size_bytes = p.stat().st_size
    except OSError as exc:
        raise InputQualityError("The video file cannot be read.") from exc
    if size_bytes == 0:
        raise InputQualityError("The video file is empty.")
    limit_mb = max_upload_mb if max_upload_mb is not None else get_settings().max_upload_mb
    if size_bytes > limit_mb * _BYTES_PER_MB:
        raise InputQualityError(f"The video is larger than the {limit_mb} MB limit.")
    with _open(p) as cap:
        if not cap.isOpened():
            raise InputQualityError("The file is not a readable video (corrupt or unsupported format).")
        fps = float(cap.get(cv2.CAP_PROP_FPS))
        width_px = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
        height_px = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT))
    if not math.isfinite(fps) or fps <= 0 or frame_count <= 0 or width_px <= 0 or height_px <= 0:
        raise InputQualityError("The video has no readable frames or an invalid frame rate.")
    duration_s = frame_count / fps
    if min(width_px, height_px) < MIN_SHORT_SIDE_PX:
        raise InputQualityError(
            f"The video resolution is too low ({width_px}x{height_px}); "
            f"at least {MIN_SHORT_SIDE_PX} px on the short side is needed."
        )
    if duration_s < MIN_DURATION_S:
        raise InputQualityError(
            f"The video is too short ({duration_s:.1f} s); "
            f"walk around the whole car for at least {MIN_DURATION_S:.0f} s."
        )
    return VideoProbe(p, fps, width_px, height_px, frame_count, duration_s, size_bytes)


def _analysis_gray(frame: BgrImage) -> GrayImage:
    long_edge = max(frame.shape[:2])
    if long_edge > ANALYSIS_LONG_EDGE_PX:
        scale = ANALYSIS_LONG_EDGE_PX / long_edge
        frame = cv2.resize(frame, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
    gray: GrayImage = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
    return gray


def _dhash(gray: GrayImage) -> int:
    small = cv2.resize(gray, (_DHASH_W, _DHASH_H), interpolation=cv2.INTER_AREA)
    bits = (small[:, 1:] > small[:, :-1]).flatten()
    value = 0
    for bit in bits:
        value = (value << 1) | int(bit)
    return value


def hamming_distance(a: int, b: int) -> int:
    return (a ^ b).bit_count()


def decode_jpeg(frame: SelectedFrame) -> BgrImage:
    """Decode a selected frame back to a BGR array (for evidence crops)."""
    arr = cv2.imdecode(np.frombuffer(frame.jpeg, dtype=np.uint8), cv2.IMREAD_COLOR)
    if arr is None:
        raise InputQualityError("A stored frame could not be decoded.")
    result: BgrImage = arr
    return result


def _encode(frame: BgrImage) -> bytes:
    ok, buf = cv2.imencode(".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, JPEG_QUALITY])
    if not ok:
        raise InputQualityError("A video frame could not be encoded.")
    return bytes(buf.tobytes())


def _timestamp_s(cap: cv2.VideoCapture, index: int, fps: float, last_t_s: float) -> float:
    """CAP_PROP_POS_MSEC (VFR-safe); fall back to index / fps when missing or not increasing."""
    pos_s = float(cap.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
    if math.isfinite(pos_s) and pos_s >= 0 and (index == 0 or pos_s > last_t_s):
        return pos_s
    return index / fps


def select_frames(
    path: Path | str,
    *,
    sample_interval_s: float = SAMPLE_INTERVAL_S,
    max_frames: int = MAX_FRAMES,
    max_upload_mb: int | None = None,
) -> FrameSelection:
    """Stream the video once; keep the sharpest frame per window minus blurry and near-duplicate ones."""
    probe = probe_video(path, max_upload_mb=max_upload_mb)
    interval_s = max(sample_interval_s, probe.duration_s / max_frames)
    all_sharp: list[float] = []
    picks: list[_Candidate] = []
    best: _Candidate | None = None
    best_frame: BgrImage | None = None
    window_id = -1
    dark = bright = index = 0
    last_t_s = -1.0

    with _open(probe.path) as cap:
        while True:
            ok, frame = cap.read()
            if not ok:
                break
            t_s = _timestamp_s(cap, index, probe.fps, last_t_s)
            last_t_s = t_s
            gray = _analysis_gray(frame)
            sharp = float(cv2.Laplacian(gray, cv2.CV_64F).var())
            all_sharp.append(sharp)
            mean_grey = float(gray.mean())
            dark += mean_grey < DARK_MEAN_GREY
            bright += mean_grey > BRIGHT_MEAN_GREY
            wid = int(t_s // interval_s)
            if wid != window_id:
                if best is not None and best_frame is not None:
                    best.jpeg = _encode(best_frame)
                    picks.append(best)
                window_id, best, best_frame = wid, None, None
            if best is None or sharp > best.sharpness:
                height_px, width_px = frame.shape[:2]
                best = _Candidate(index, t_s, sharp, _dhash(gray), width_px, height_px)
                best_frame = frame
            index += 1
        if best is not None and best_frame is not None:
            best.jpeg = _encode(best_frame)
            picks.append(best)

    if index == 0:
        raise InputQualityError("The video has no decodable frames.")
    median = float(np.median(np.asarray(all_sharp)))
    kept: list[SelectedFrame] = []
    dropped_blurry = dropped_dup = 0
    for cand in picks:
        rel = cand.sharpness / median if median > 0 else 1.0
        if rel < BLUR_REL_MIN:
            dropped_blurry += 1
            continue
        if kept and hamming_distance(kept[-1].dhash, cand.dhash) <= DEDUP_MAX_HAMMING:
            dropped_dup += 1
            continue
        kept.append(
            SelectedFrame(
                cand.index,
                cand.t_s,
                cand.sharpness,
                rel,
                cand.dhash,
                cand.jpeg,
                cand.width_px,
                cand.height_px,
            )
        )
    if len(kept) < MIN_USABLE_FRAMES:
        raise InputQualityError(
            f"Only {len(kept)} usable frames found (need {MIN_USABLE_FRAMES}); film a longer, steadier walk-around."
        )
    flags: list[Flag] = []
    if dropped_blurry / len(picks) > BLURRY_FLAG_SHARE:
        flags.append(
            Flag(code=FlagCode.BLURRY, message=f"{dropped_blurry} of {len(picks)} windows were too blurry")
        )
    if dark / index > EXPOSURE_FLAG_SHARE:
        flags.append(Flag(code=FlagCode.UNDEREXPOSED, message=f"{dark} of {index} frames are very dark"))
    if bright / index > EXPOSURE_FLAG_SHARE:
        flags.append(Flag(code=FlagCode.OVEREXPOSED, message=f"{bright} of {index} frames are overexposed"))
    report = QualityReport(tuple(flags), index, len(picks), dropped_blurry, dropped_dup, dark, bright)
    logger.info("selected %d/%d windows from %d frames", len(kept), len(picks), index)
    return FrameSelection(probe, tuple(kept), interval_s, report)
