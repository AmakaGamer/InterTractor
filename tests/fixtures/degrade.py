"""Synthetic sidewall-like images and degraders (blur, noise, dark, ...). No real tyres, no RODI data.

Tests load this file by path (pytest runs with ``--import-mode=importlib``), see tests/tyre/test_imageprep.py.
Every function is deterministic (seeded RNG).
"""

from __future__ import annotations

import io

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont


def make_sidewall(
    size_px: tuple[int, int] = (1200, 900), text: str = "205/55 R16 91V  DOT 4219", seed: int = 0
) -> Image.Image:
    """Grey-on-grey 'embossed' text on a noisy dark-grey canvas."""
    w, h = size_px
    rng = np.random.default_rng(seed)
    base = rng.normal(90, 6, (h, w)).clip(0, 255).astype(np.uint8)
    img = Image.fromarray(base, "L").convert("RGB")
    draw = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=max(12, h // 8))
    for i, line in enumerate(text.split("  ")):
        y = h // 6 + i * (h // 4)
        draw.text((w // 10 + 2, y + 2), line, fill=(60, 60, 60), font=font)
        draw.text((w // 10, y), line, fill=(170, 170, 170), font=font)
    return img


def blur(img: Image.Image, radius: float = 8.0) -> Image.Image:
    return img.filter(ImageFilter.GaussianBlur(radius))


def add_noise(img: Image.Image, sigma: float = 40.0, seed: int = 1) -> Image.Image:
    rng = np.random.default_rng(seed)
    arr = np.asarray(img).astype(np.float64) + rng.normal(0, sigma, (img.height, img.width, 1))
    return Image.fromarray(arr.clip(0, 255).astype(np.uint8), "RGB")


def darken(img: Image.Image, factor: float = 0.15) -> Image.Image:
    return Image.fromarray((np.asarray(img) * factor).astype(np.uint8), "RGB")


def overexpose(img: Image.Image, gain: float = 3.0) -> Image.Image:
    return Image.fromarray((np.asarray(img).astype(np.float64) * gain).clip(0, 255).astype(np.uint8), "RGB")


def add_glare(img: Image.Image, radius_fraction: float = 0.2) -> Image.Image:
    """One saturated white disc (a flash hotspot) in the middle."""
    out = img.copy()
    w, h = out.size
    r = int(min(w, h) * radius_fraction)
    ImageDraw.Draw(out).ellipse((w // 2 - r, h // 2 - r, w // 2 + r, h // 2 + r), fill=(255, 255, 255))
    return out


def rotate(img: Image.Image, degrees: float = 30.0) -> Image.Image:
    return img.rotate(degrees, expand=True, fillcolor=(0, 0, 0))


def crop(img: Image.Image, fraction: float = 0.4) -> Image.Image:
    """Keep only the top-left ``fraction`` of each side (partial view)."""
    return img.crop((0, 0, max(1, int(img.width * fraction)), max(1, int(img.height * fraction))))


def tiny(img: Image.Image, long_edge_px: int = 64) -> Image.Image:
    scale = long_edge_px / max(img.size)
    return img.resize((max(1, round(img.width * scale)), max(1, round(img.height * scale))))


def huge(size_px: tuple[int, int] = (5000, 4000), seed: int = 0) -> Image.Image:
    """Large canvas built by upscaling a small sidewall (cheap to make)."""
    return make_sidewall((1250, 1000), seed=seed).resize(size_px, Image.Resampling.BILINEAR)


def to_bytes(img: Image.Image, fmt: str = "JPEG", orientation: int | None = None, quality: int = 92) -> bytes:
    """Encode; ``orientation`` (EXIF tag 0x0112, 1-8) is written for JPEG/PNG when given."""
    buf = io.BytesIO()
    kwargs: dict[str, object] = {}
    if fmt == "JPEG":
        kwargs["quality"] = quality
    if orientation is not None:
        exif = Image.Exif()
        exif[0x0112] = orientation
        kwargs["exif"] = exif.tobytes()
    img.save(buf, format=fmt, **kwargs)
    return buf.getvalue()


def exif_rotated(img: Image.Image, orientation: int = 6) -> bytes:
    """JPEG bytes whose stored pixels are ``img`` but whose EXIF asks for a rotation."""
    return to_bytes(img, "JPEG", orientation=orientation)


def corrupted(data: bytes, keep_fraction: float = 0.3) -> bytes:
    """Truncate and garble the tail of valid image bytes."""
    cut = max(8, int(len(data) * keep_fraction))
    return data[:cut] + bytes((b ^ 0x5A) for b in data[cut : cut + 64])


def wrong_format() -> bytes:
    """Plain text, to be saved with an image extension."""
    return b"this is not an image, just text saved as .jpg\n" * 20
