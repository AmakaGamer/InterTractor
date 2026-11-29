"""Customer-signature validation for the intake sheet (slot C).

The signature arrives as an untrusted PNG upload. ``clean_signature_png`` checks magic bytes, size, dimensions and
that it is not blank, then re-encodes it flattened on white as greyscale PNG (all metadata dropped). Nothing here
logs the image, its base64 or any name; errors carry fixed texts only.
"""

from __future__ import annotations

import io
from typing import Final

from PIL import Image, UnidentifiedImageError

from rodi.api.errors import ApiProblem
from rodi.report.layout import clean_text

PNG_MAGIC: Final = b"\x89PNG\r\n\x1a\n"
MAX_SIGNATURE_BYTES: Final = 256 * 1024  # guess: a 1200x600 line drawing compresses to a few tens of KB
MAX_SIGNATURE_WIDTH_PX: Final = 1200  # plan S2; the app crops its pad to this size
MAX_SIGNATURE_HEIGHT_PX: Final = 600
MAX_SIGNATURE_PIXELS: Final = 1_000_000  # 1 MP, plan S2
INK_BELOW_GREY: Final = (
    250  # guess: greyscale level (0-255) under which a pixel counts as ink (anti-aliasing)
)
MIN_INK_PIXELS: Final = 40  # plan S2: fewer non-white pixels than this is a blank pad, not a signature
MAX_INK_RATIO: Final = (
    0.30  # guess: a pen signature covers a few percent of its pad; over 30% is not handwriting
)
MAX_FIELD_CHARS: Final = {"customer_name": 80, "receptionist_name": 80, "observations": 300}


def _invalid() -> ApiProblem:
    return ApiProblem(422, "signature_invalid", "The signature must be a valid PNG image")


def _open_checked(data: bytes) -> Image.Image:
    """Open the PNG and enforce format and dimension limits before decoding pixels."""
    if not data.startswith(PNG_MAGIC):
        raise _invalid()
    try:
        probe = Image.open(
            io.BytesIO(data)
        )  # lazy: reads the header only, so the caps are checked pre-decode
        _check_dimensions(probe.size, probe.format)
        probe.verify()  # structural check; the image is unusable afterwards, so reopen
        return Image.open(io.BytesIO(data))
    except (UnidentifiedImageError, OSError, SyntaxError, ValueError, Image.DecompressionBombError):
        raise _invalid() from None


def _check_dimensions(size_px: tuple[int, int], image_format: str | None) -> None:
    width_px, height_px = size_px
    if image_format != "PNG" or width_px < 1 or height_px < 1:
        raise _invalid()
    too_big = width_px > MAX_SIGNATURE_WIDTH_PX or height_px > MAX_SIGNATURE_HEIGHT_PX
    if too_big or width_px * height_px > MAX_SIGNATURE_PIXELS:
        raise ApiProblem(422, "signature_invalid", "The signature image dimensions are too large")


def _flatten_on_white(image: Image.Image) -> Image.Image:
    """Greyscale copy composited on white (transparent pixels become white)."""
    try:
        rgba = image.convert("RGBA")
    except (OSError, ValueError):
        raise _invalid() from None
    canvas = Image.new("RGBA", rgba.size, (255, 255, 255, 255))
    canvas.alpha_composite(rgba)
    return canvas.convert("L")


def _ink_pixels(grey: Image.Image) -> int:
    histogram = grey.histogram()
    return sum(histogram[:INK_BELOW_GREY])


def clean_signature_png(data: bytes) -> bytes:
    """Validate an uploaded signature and return a metadata-free greyscale PNG.

    Raises ApiProblem 413 ``too_large``, 422 ``signature_invalid`` or 422 ``signature_empty``.
    """
    if len(data) > MAX_SIGNATURE_BYTES:
        raise ApiProblem(413, "too_large", "The signature image is too large")
    image = _open_checked(data)
    grey = _flatten_on_white(image)
    ink = _ink_pixels(grey)
    if ink < MIN_INK_PIXELS:
        raise ApiProblem(422, "signature_empty", "The signature is empty")
    if ink > MAX_INK_RATIO * grey.width * grey.height:
        raise _invalid()  # a pad that is mostly dark is a filled block or a photo, not a signature
    out = io.BytesIO()
    grey.save(out, format="PNG", optimize=True)
    return out.getvalue()


def check_text_fields(fields: dict[str, str | None]) -> dict[str, str | None]:
    """Strip each optional text and enforce its cap (422 ``field_too_long``); blank becomes None."""
    cleaned: dict[str, str | None] = {}
    for name, value in fields.items():
        text = clean_text(value) if value else ""
        if len(text) > MAX_FIELD_CHARS[name]:
            raise ApiProblem(422, "field_too_long", f"{name} is too long")
        cleaned[name] = text or None
    return cleaned
