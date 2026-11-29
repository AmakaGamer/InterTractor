"""Safe image input gate, quality report and view generation for the sidewall reader (L2).

``cv2`` and ``pillow_heif`` are imported lazily inside functions: importing ``rodi.tyre`` must never need them
(an ImportError at import time would break L1 through the registry).

Pipeline: ``prepare_image`` (gate + EXIF transpose + quality) -> ``build_views`` (overview + overlapping full-res tiles,
optionally CLAHE-enhanced). Everything is deterministic: same file -> same hashes and same view bytes.
"""

from __future__ import annotations

import enum
import hashlib
import io
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any

from PIL import Image, ImageFilter, ImageOps

from rodi.contracts import Flag, FlagCode
from rodi.errors import InputQualityError
from rodi.llm import ImageInput

if TYPE_CHECKING:
    import numpy as np

logger = logging.getLogger(__name__)

# --- Thresholds: all "guess, calibrate at step 6" unless a source is given. --------------------------------------
MAX_FILE_BYTES = 50 * 1024 * 1024  # guess, calibrate at step 6
MAX_DECODE_PIXELS = (
    100_000_000  # guess: decompression-bomb guard (header check), above this we refuse to decode
)
MAX_LONG_EDGE_PX = 12_000  # guess: larger images are downscaled, not rejected
MIN_LONG_EDGE_PX = 200  # guess: below this the image is unusable
LOW_RES_LONG_EDGE_PX = 800  # guess: below this LOW_RESOLUTION is flagged but the image is still read
VIEW_LONG_EDGE_PX = 1600  # plan section 3: overview and tile long edge
TILE_FRACTION = 0.55  # plan section 3: 2x2 tiles of 55% x 55% -> 10% overlap
JPEG_QUALITY = 85  # plan section 3
ROTATION_FILL_RGB = (
    128,
    128,
    128,
)  # neutral grey corners after rotating a photo (no fake edges at the border)
QUALITY_GREY_LONG_EDGE_PX = 1024  # plan section 3: grey copy used for the quality metrics
BLUR_BELOW = 60.0  # guess, calibrate at step 6: variance of Laplacian on the 1024 px grey copy
UNDEREXPOSED_MEAN_BELOW = 40.0  # guess, calibrate at step 6 (0-255 grey)
OVEREXPOSED_MEAN_ABOVE = 215.0  # guess, calibrate at step 6
CLIPPED_FRACTION_ABOVE = 0.25  # guess, calibrate at step 6
CLIPPED_LOW_LEVEL = 5  # guess: grey level treated as crushed black
CLIPPED_HIGH_LEVEL = 250  # guess: grey level treated as blown out
GLARE_LEVEL = 250  # guess, calibrate at step 6
GLARE_BLOB_FRACTION_ABOVE = (
    0.03  # guess, calibrate at step 6: largest blob of GLARE_LEVEL pixels over this area
)
UNUSABLE_MEAN_BELOW = 8.0  # guess: near-black -> no model call
UNUSABLE_STD_BELOW = 3.0  # guess: uniform image -> no model call
CLAHE_CLIP_LIMIT = 2.0  # plan section 3
CLAHE_TILE_GRID = 8  # plan section 3
UNSHARP_RADIUS_PX = 2.0  # guess, calibrate at step 6: third-read view (greyscale + unsharp mask)
UNSHARP_PERCENT = 150  # guess, calibrate at step 6
UNSHARP_THRESHOLD = 2  # guess, calibrate at step 6

_ALLOWED_FORMATS = frozenset({"JPEG", "MPO", "PNG", "WEBP", "HEIF"})
_HEIF_BRANDS = frozenset({b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis", b"mif1", b"msf1"})
_heif_registered = False


class ViewSet(enum.StrEnum):
    OVERVIEW = "overview"  # the downscaled whole photo only (cheapest; L2 eval variant)
    OVERVIEW_TILES = "overview_tiles"
    ENHANCED = "enhanced"  # same geometry, CLAHE applied: the decorrelated re-read
    SHARPENED = "sharpened"  # same geometry, greyscale + unsharp mask: the third, tie-breaking read


@dataclass(frozen=True)
class QualityReport:
    """Image quality metrics + flags. ``unusable_reason`` set -> do not call the model for this image."""

    width_px: int
    height_px: int
    sharpness: float
    mean_grey: float
    std_grey: float
    clipped_dark_fraction: float
    clipped_bright_fraction: float
    glare_fraction: float
    flags: tuple[Flag, ...] = ()
    unusable_reason: str | None = None


@dataclass(frozen=True)
class PreparedImage:
    """A gated, EXIF-transposed image with its quality report. ``pixels`` is the full-res decoded RGB image."""

    name: str  # basename only, never a full path
    sha256: str  # of the original file bytes
    quality: QualityReport
    pixels: Image.Image = field(repr=False, compare=False)


def _cv2() -> Any:
    import cv2  # lazy: keeps ``import rodi.tyre`` free of OpenCV

    return cv2


def _register_heif() -> None:
    global _heif_registered
    if _heif_registered:
        return
    try:
        import pillow_heif  # lazy
    except ImportError as exc:
        raise InputQualityError("HEIC not supported (pillow-heif is not installed)") from exc
    pillow_heif.register_heif_opener()
    _heif_registered = True


def _looks_heif(data: bytes) -> bool:
    return len(data) >= 12 and data[4:8] == b"ftyp" and data[8:12] in _HEIF_BRANDS


def _decode(data: bytes, name: str) -> Image.Image:
    """Decode untrusted bytes into an EXIF-transposed RGB image or raise ``InputQualityError``."""
    if not data:
        raise InputQualityError(f"{name}: empty file")
    if _looks_heif(data):
        _register_heif()
    try:
        img = Image.open(io.BytesIO(data))  # lazy: reads the header only
        if img.format not in _ALLOWED_FORMATS:
            raise InputQualityError(f"{name}: unsupported image format")
        if img.width * img.height > MAX_DECODE_PIXELS:  # explicit header check before any pixel is decoded
            raise InputQualityError(f"{name}: image too large to decode safely")
        img.load()
        transposed = ImageOps.exif_transpose(img)
        return transposed.convert("RGB")
    except InputQualityError:
        raise
    except Image.DecompressionBombError as exc:
        raise InputQualityError(f"{name}: image too large to decode safely") from exc
    except (OSError, ValueError, SyntaxError, EOFError, TypeError) as exc:
        # Pillow raises these for truncated/garbled/non-image bytes (UnidentifiedImageError is an OSError).
        raise InputQualityError(f"{name}: not a readable image") from exc


def _grey_copy(rgb: np.ndarray[Any, Any]) -> np.ndarray[Any, Any]:
    cv2 = _cv2()
    grey = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
    h, w = grey.shape
    scale = QUALITY_GREY_LONG_EDGE_PX / max(h, w)
    if scale < 1.0:
        grey = cv2.resize(
            grey, (max(1, round(w * scale)), max(1, round(h * scale))), interpolation=cv2.INTER_AREA
        )
    return grey  # type: ignore[no-any-return]


def assess_quality(img: Image.Image) -> QualityReport:
    """Compute metrics and flags for an RGB image. Never raises on content; flags only."""
    import numpy as np

    cv2 = _cv2()
    width, height = img.size
    grey = _grey_copy(np.asarray(img))
    sharpness = float(cv2.Laplacian(grey, cv2.CV_64F).var())
    mean = float(grey.mean())
    std = float(grey.std())
    dark = float((grey <= CLIPPED_LOW_LEVEL).mean())
    bright = float((grey >= CLIPPED_HIGH_LEVEL).mean())
    glare_mask = (grey >= GLARE_LEVEL).astype(np.uint8)
    glare = 0.0
    if glare_mask.any():
        _, _, stats, _ = cv2.connectedComponentsWithStats(glare_mask, connectivity=8)
        glare = float(stats[1:, cv2.CC_STAT_AREA].max()) / glare_mask.size

    flags: list[Flag] = []
    unusable: str | None = None
    long_edge = max(width, height)
    if long_edge < MIN_LONG_EDGE_PX:
        unusable = f"image too small ({width}x{height} px)"
        flags.append(Flag(code=FlagCode.LOW_RESOLUTION, message=unusable))
    elif long_edge < LOW_RES_LONG_EDGE_PX:
        flags.append(Flag(code=FlagCode.LOW_RESOLUTION, message=f"low resolution ({width}x{height} px)"))
    if mean < UNUSABLE_MEAN_BELOW or std < UNUSABLE_STD_BELOW:
        unusable = unusable or "image is near-black or uniform"
    if sharpness < BLUR_BELOW:
        flags.append(Flag(code=FlagCode.BLURRY, message=f"sharpness {sharpness:.1f} below {BLUR_BELOW:.0f}"))
    if mean < UNDEREXPOSED_MEAN_BELOW or dark > CLIPPED_FRACTION_ABOVE:
        flags.append(Flag(code=FlagCode.UNDEREXPOSED, message=f"mean grey {mean:.0f}, {dark:.0%} crushed"))
    if mean > OVEREXPOSED_MEAN_ABOVE or bright > CLIPPED_FRACTION_ABOVE:
        flags.append(Flag(code=FlagCode.OVEREXPOSED, message=f"mean grey {mean:.0f}, {bright:.0%} blown out"))
    if glare > GLARE_BLOB_FRACTION_ABOVE:
        flags.append(Flag(code=FlagCode.GLARE, message=f"glare blob covers {glare:.0%} of the image"))
    return QualityReport(
        width_px=width,
        height_px=height,
        sharpness=sharpness,
        mean_grey=mean,
        std_grey=std,
        clipped_dark_fraction=dark,
        clipped_bright_fraction=bright,
        glare_fraction=glare,
        flags=tuple(flags),
        unusable_reason=unusable,
    )


def prepare_image(path: Path | str) -> PreparedImage:
    """Gate one file: size cap, magic-byte format check, bomb guard, EXIF transpose, quality report.

    Raises ``InputQualityError`` (message names only the basename) when the file cannot be used at all.
    """
    p = Path(path)
    name = p.name
    try:
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            raise InputQualityError(f"{name}: file larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
        data = p.read_bytes()
    except OSError as exc:
        raise InputQualityError(f"{name}: cannot read file") from exc
    return prepare_bytes(data, name=name)


def prepare_bytes(data: bytes, *, name: str = "image") -> PreparedImage:
    """Same as ``prepare_image`` for bytes already in memory."""
    if len(data) > MAX_FILE_BYTES:
        raise InputQualityError(f"{name}: file larger than {MAX_FILE_BYTES // (1024 * 1024)} MB")
    img = _decode(data, name)
    if max(img.size) > MAX_LONG_EDGE_PX:
        scale = MAX_LONG_EDGE_PX / max(img.size)
        img = img.resize(
            (max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.Resampling.LANCZOS
        )
    return PreparedImage(
        name=name, sha256=hashlib.sha256(data).hexdigest(), quality=assess_quality(img), pixels=img
    )


def _fit(img: Image.Image, long_edge_px: int) -> Image.Image:
    """Downscale so the long edge is at most ``long_edge_px`` (never upscale)."""
    scale = long_edge_px / max(img.size)
    if scale >= 1.0:
        return img
    return img.resize(
        (max(1, round(img.width * scale)), max(1, round(img.height * scale))), Image.Resampling.LANCZOS
    )


def _clahe(img: Image.Image) -> Image.Image:
    import numpy as np

    cv2 = _cv2()
    lab = cv2.cvtColor(np.asarray(img), cv2.COLOR_RGB2LAB)
    clahe = cv2.createCLAHE(clipLimit=CLAHE_CLIP_LIMIT, tileGridSize=(CLAHE_TILE_GRID, CLAHE_TILE_GRID))
    lab[:, :, 0] = clahe.apply(lab[:, :, 0])
    return Image.fromarray(cv2.cvtColor(lab, cv2.COLOR_LAB2RGB), "RGB")


def _sharpen(img: Image.Image) -> Image.Image:
    grey = ImageOps.grayscale(img).filter(
        ImageFilter.UnsharpMask(
            radius=UNSHARP_RADIUS_PX, percent=UNSHARP_PERCENT, threshold=UNSHARP_THRESHOLD
        )
    )
    return grey.convert("RGB")


def _to_jpeg(img: Image.Image) -> ImageInput:
    buf = io.BytesIO()
    img.save(buf, format="JPEG", quality=JPEG_QUALITY)  # no exif/icc passed -> stripped
    return ImageInput(data=buf.getvalue(), mime_type="image/jpeg")


def tile_boxes(width_px: int, height_px: int) -> list[tuple[int, int, int, int]]:
    """2x2 overlapping tile boxes (left, top, right, bottom) in order TL, TR, BL, BR."""
    tw = max(1, round(width_px * TILE_FRACTION))
    th = max(1, round(height_px * TILE_FRACTION))
    xs = (0, width_px - tw)
    ys = (0, height_px - th)
    return [(x, y, x + tw, y + th) for y in ys for x in xs]


def rotated_upright(img: Image.Image, clockwise_deg: float) -> Image.Image:
    """``img`` turned clockwise by ``clockwise_deg`` (canvas expanded, corners filled neutral grey)."""
    if clockwise_deg % 360 == 0:
        return img
    return img.rotate(
        -clockwise_deg, resample=Image.Resampling.BICUBIC, expand=True, fillcolor=ROTATION_FILL_RGB
    )


def build_views(
    prepared: PreparedImage, view_set: ViewSet = ViewSet.OVERVIEW_TILES, *, rotation_deg: float = 0.0
) -> list[ImageInput]:
    """Overview first, then (only if the source long edge >= 1600 px) four full-res tiles TL, TR, BL, BR.

    ``rotation_deg`` turns the full-res photo clockwise first (text made upright), so tiles keep full resolution.

    ``OVERVIEW`` is the overview alone (no tiles, no filter).

    ``ENHANCED`` applies CLAHE and ``SHARPENED`` greyscale + unsharp mask to every view, so each of the three
    view sets of one image has different bytes (a repeated request would only hit the cache and fake a vote).
    """
    img = rotated_upright(prepared.pixels, rotation_deg)
    views = [_fit(img, VIEW_LONG_EDGE_PX)]
    if view_set is not ViewSet.OVERVIEW and max(img.size) >= VIEW_LONG_EDGE_PX:
        views.extend(_fit(img.crop(box), VIEW_LONG_EDGE_PX) for box in tile_boxes(*img.size))
    if view_set is ViewSet.ENHANCED:
        views = [_clahe(v) for v in views]
    elif view_set is ViewSet.SHARPENED:
        views = [_sharpen(v) for v in views]
    return [_to_jpeg(v) for v in views]
