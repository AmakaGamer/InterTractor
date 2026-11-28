"""Stage 1: decode an image and compute a coarse tread ROI mask.

Entry point: :func:`preprocess`.

Returns a :class:`~rodi.tread.types.Preprocessed` with EXIF-corrected BGR,
greyscale, and an ROI mask (dtype uint8, values {0, 255}) that excludes bright
floor / glare clutter so later pipeline stages focus on the tread region.

Failure behaviour: corrupt bytes or a missing file raise
:class:`~rodi.errors.InputQualityError` before the result is built.
"""

from __future__ import annotations

import logging
from pathlib import Path

import cv2
import numpy as np
import pillow_heif
from PIL import Image, ImageOps, UnidentifiedImageError

from rodi.errors import InputQualityError
from rodi.tread.types import Preprocessed

logger = logging.getLogger(__name__)

# Register HEIC support once at import time (matches quality.py pattern).
pillow_heif.register_heif_opener()

# ROI thresholds — tunable; source: plan §8 prototype observations.
# Pixels brighter than this luma value are considered floor / glare (not tread).
_LUMA_FLOOR_THRESHOLD: int = 200  # 0-255; plan §8: "mask out bright floor by luma > 200"

# Morphological kernel size (pixels) for closing small holes in the dark mask.
_MORPH_CLOSE_KERNEL_PX: int = 15  # ~1 cm at 1500 px wide; large enough to bridge thin groove gaps


def _decode_exif(path: Path) -> np.ndarray:
    """Load an image from *path* with EXIF rotation applied.

    Returns a BGR uint8 ndarray of shape (H, W, 3).
    Raises :class:`~rodi.errors.InputQualityError` on corrupt bytes or missing file.
    """
    try:
        with Image.open(path) as pil_img:
            rotated = ImageOps.exif_transpose(pil_img) or pil_img
            rgb = np.asarray(rotated.convert("RGB"))
    except FileNotFoundError as exc:
        raise InputQualityError(f"file not found: {path}") from exc
    except (UnidentifiedImageError, OSError) as exc:
        raise InputQualityError(f"cannot decode {path.name}: {exc}") from exc
    return cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR)


def _build_roi_mask(gray: np.ndarray) -> np.ndarray:
    """Return a coarse ROI mask (uint8, values {0, 255}) that covers the tread.

    Strategy (plan §8):
    1. Threshold out bright floor/glare pixels (luma > _LUMA_FLOOR_THRESHOLD).
    2. Morphologically close holes in the resulting dark mask.
    3. Keep only the largest connected component that contains the image centre
       so isolated dark patches at the border are discarded.

    *gray* has shape (H, W), dtype uint8.  Returns same shape.
    """
    h, w = gray.shape

    # Step 1: dark-pixel binary mask (candidate tread pixels).
    dark_mask = np.where(gray <= _LUMA_FLOOR_THRESHOLD, np.uint8(255), np.uint8(0))

    # Step 2: morphological closing to fill small inter-groove bright ribs.
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (_MORPH_CLOSE_KERNEL_PX, _MORPH_CLOSE_KERNEL_PX))
    closed = cv2.morphologyEx(dark_mask, cv2.MORPH_CLOSE, kernel)

    # Step 3: connected components; pick the one containing the image centre.
    num_labels, labels, stats, _ = cv2.connectedComponentsWithStats(closed, connectivity=8)

    if num_labels <= 1:
        # No dark region found — return the whole image to avoid a fully-zero mask.
        logger.warning("preprocess: no dark connected component found; using full frame as ROI")
        return np.full((h, w), 255, dtype=np.uint8)

    cy, cx = h // 2, w // 2
    centre_label = int(labels[cy, cx])

    if centre_label != 0:
        # The centre pixel belongs to a dark component — use it.
        chosen_label = centre_label
    else:
        # Centre landed on background; fall back to the largest non-background component.
        areas = stats[1:, cv2.CC_STAT_AREA]  # skip label 0 (background)
        chosen_label = int(np.argmax(areas)) + 1  # +1 to re-index past background
        logger.debug(
            "preprocess: image centre is background; using largest dark component (label %d)",
            chosen_label,
        )

    roi: np.ndarray = np.where(labels == chosen_label, np.uint8(255), np.uint8(0))
    return roi


def preprocess(path: Path) -> Preprocessed:
    """Decode *path* and compute a coarse tread ROI mask.

    Applies EXIF rotation (via PIL), supports HEIC via pillow-heif.
    Converts to BGR uint8 and derives greyscale and an ROI mask.

    Returns a :class:`~rodi.tread.types.Preprocessed` with:
    - ``bgr``: shape (H, W, 3), dtype uint8, BGR channel order.
    - ``gray``: shape (H, W), dtype uint8, luminance.
    - ``roi_mask``: shape (H, W), dtype uint8, {0, 255}; 255 = likely tread.

    Raises :class:`~rodi.errors.InputQualityError` on corrupt or missing input.
    Does NOT re-run the quality gate — call :func:`rodi.tread.quality.check_image`
    separately for blurriness, exposure, and resolution checks.
    """
    bgr = _decode_exif(path)
    gray = cv2.cvtColor(bgr, cv2.COLOR_BGR2GRAY)
    roi_mask = _build_roi_mask(gray)

    logger.debug(
        "preprocess: %s → shape=%s roi_coverage=%.1f%%",
        path.name,
        bgr.shape,
        float(np.count_nonzero(roi_mask)) / roi_mask.size * 100.0,
    )
    return Preprocessed(bgr=bgr, gray=gray, roi_mask=roi_mask)
