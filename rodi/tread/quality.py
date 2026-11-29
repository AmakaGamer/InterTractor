"""Image-quality gate for L3 photos.

Pure, side-effect-free checks reused by every L3 measurer (stub, future
coin-reference, future VLM). Decoding is EXIF-aware; HEIC is supported via
pillow-heif. Corrupt bytes raise :class:`InputQualityError` so the caller
converts them to an UNMEASURABLE result with an OBJECT_NOT_FOUND flag.

Thresholds are seeded from the robustness rule and the capture protocol
(docs/capture-protocol.md section 1); tuned against real phone photos in
data/own/tread/coin_examples/ (see D-032).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

from rodi.contracts import Flag, FlagCode
from rodi.errors import InputQualityError

logger = logging.getLogger(__name__)
pillow_heif.register_heif_opener()

# Thresholds. Rationale noted inline; all are tunable on labelled data.
MIN_SHORT_SIDE_PX = 1200  # from capture protocol section 1
# BLURRY_LAPLACIAN_VAR: lowered from 100.0 to 35.0 on 2026-11-29 (D-032).
# Measured on the 17 coin_examples after the 4096-px long-side downscale
# applied by _downscale_if_large: human-sharp tread shots score 60-230;
# obvious motion-blurred shots score < 30. Threshold 35 passes 10/17 real
# photos while still catching blur. Synthetic sharp fixtures score > 10000,
# synthetic GaussianBlur(51,15) fixtures score < 1 -- both well-separated.
BLURRY_LAPLACIAN_VAR = 35.0
UNDEREXPOSED_MEAN_LUMA = 40.0  # 0-255
OVEREXPOSED_MEAN_LUMA = 220.0
GLARE_CLIP_FRACTION = 0.02  # >2% of pixels at 255 counts as glare
MAX_SIDE_PX = 4096  # oversize -> downscale (not reject); applied before analysis


@dataclass(frozen=True)
class QualityReport:
    """Per-image quality summary. All floats are rounded for stable logging."""

    width_px: int
    height_px: int
    sharpness: float  # Laplacian variance on the luminance channel
    mean_luma: float  # 0-255
    clipped_fraction: float  # share of pixels at 255 in any channel
    flags: tuple[Flag, ...] = field(default_factory=tuple)

    @property
    def usable(self) -> bool:
        """True if no blocking flag is present (callers decide what blocks).

        BLURRY is **advisory**, not blocking (D-034, robustness-uncertainty.md:
        "quality check warns, it does not block"). The measurement still runs
        and BLURRY propagates as a flag on the zone/tyre result so the UI can
        show a "retake" hint while still displaying the number.
        """
        blocking = {
            FlagCode.UNDEREXPOSED,
            FlagCode.OVEREXPOSED,
            FlagCode.LOW_RESOLUTION,
        }
        return not any(f.code in blocking for f in self.flags)


def _decode(path: Path) -> np.ndarray:
    """Return an EXIF-rotated BGR image. Raises InputQualityError on unreadable bytes."""
    try:
        with Image.open(path) as pil_img:
            rotated = ImageOps.exif_transpose(pil_img) or pil_img
            rgb = np.asarray(rotated.convert("RGB"))
    except (UnidentifiedImageError, OSError) as exc:
        raise InputQualityError(f"cannot decode {path.name}: {exc}") from exc
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _downscale_if_large(bgr: np.ndarray) -> np.ndarray:
    h, w = bgr.shape[:2]
    long_side = max(h, w)
    if long_side <= MAX_SIDE_PX:
        return bgr
    scale = MAX_SIDE_PX / long_side
    new_size = (round(w * scale), round(h * scale))
    return cv2.resize(bgr, new_size, interpolation=cv2.INTER_AREA)


def _sharpness_score(gray: np.ndarray) -> float:
    """Laplacian variance. Higher = sharper. Invariant to resolution within reason."""
    return float(cv2.Laplacian(gray, cv2.CV_64F).var())


def _exposure_stats(gray: np.ndarray, bgr: np.ndarray) -> tuple[float, float]:
    """Mean luminance and clipped-highlight fraction (any channel saturated to 255)."""
    mean_luma = float(gray.mean())
    clipped = float(np.any(bgr >= 255, axis=2).mean())
    return mean_luma, clipped


def _flag(code: FlagCode, message: str) -> Flag:
    return Flag(code=code, message=message)


def check_image(path: Path) -> QualityReport:
    """Decode and score one image. Raises :class:`InputQualityError` on corrupt bytes."""
    bgr = _downscale_if_large(_decode(path))
    h, w = bgr.shape[:2]
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    sharpness = _sharpness_score(gray)
    mean_luma, clipped = _exposure_stats(gray, bgr)

    flags: list[Flag] = []
    if min(h, w) < MIN_SHORT_SIDE_PX:
        flags.append(_flag(FlagCode.LOW_RESOLUTION, f"short side {min(h, w)}px < {MIN_SHORT_SIDE_PX}"))
    if sharpness < BLURRY_LAPLACIAN_VAR:
        flags.append(_flag(FlagCode.BLURRY, f"laplacian variance {sharpness:.1f}"))
    if mean_luma < UNDEREXPOSED_MEAN_LUMA:
        flags.append(_flag(FlagCode.UNDEREXPOSED, f"mean luma {mean_luma:.1f}"))
    elif mean_luma > OVEREXPOSED_MEAN_LUMA:
        flags.append(_flag(FlagCode.OVEREXPOSED, f"mean luma {mean_luma:.1f}"))
    if clipped > GLARE_CLIP_FRACTION:
        flags.append(_flag(FlagCode.GLARE, f"{clipped * 100:.1f}% pixels clipped"))

    report = QualityReport(
        width_px=w,
        height_px=h,
        sharpness=round(sharpness, 1),
        mean_luma=round(mean_luma, 1),
        clipped_fraction=round(clipped, 4),
        flags=tuple(flags),
    )
    logger.debug("quality %s -> %s", path.name, report)
    return report
