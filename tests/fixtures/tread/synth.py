"""Synthetic fixture generator for tread-depth unit tests.

Provides deterministic (seed-controlled) BGR uint8 images and their ground-truth
JSON sidecars so the coin detector (stage 2) and depth estimator (stage 6) have
offline test targets before any real tyre photo lands.

Run directly to (re-)generate all fixtures::

    python -m tests.fixtures.tread.synth

Units: ``_px`` = pixels, ``_mm`` = millimetres, ``_rad`` = radians.
"""

from __future__ import annotations

import hashlib
import json
import logging
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Coin-on-white fixture parameters
# ---------------------------------------------------------------------------

# 5 variants: seed, size_px, (cx, cy), (a_px, b_px), theta_rad
_COIN_ON_WHITE_VARIANTS: list[tuple[int, int, int, int, int, int, float]] = [
    (0, 400, 200, 200, 90, 70, 0.0),
    (1, 400, 220, 180, 100, 80, 0.3),
    (2, 500, 250, 260, 120, 95, -0.5),
    (3, 480, 230, 240, 80, 65, 1.1),
    (4, 420, 190, 210, 160, 130, 0.8),
]

# 5 depth variants (mm); other params held constant
_GROOVE_DEPTHS_MM: list[float] = [1.6, 3.0, 4.0, 6.0, 8.0]

# Constant params for coin-in-groove fixtures
_GROOVE_SEED_BASE = 10
_GROOVE_SIZE_PX = 480
_GROOVE_X = 180  # left edge of groove in px
_GROOVE_WIDTH_PX = 80
_COIN_RIM_MM = 3.50  # nominal €1 coin rim height (measured with calipers)
_COIN_DIAMETER_MM = 23.25
_MM_PER_PX = 0.08  # scale: 1 pixel = 0.08 mm  (12.5 px per mm)

# Gaussian noise amplitude as fraction of max pixel value (2% = ~5 DN on 8-bit)
_NOISE_FRAC = 0.02


# ---------------------------------------------------------------------------
# Spec dataclasses
# ---------------------------------------------------------------------------


@dataclass
class CoinOnWhiteSpec:
    """Fully specifies one coin-on-white synthetic image.

    Attributes are in px or radians as noted.
    """

    seed: int
    size_px: int
    coin_cx: int  # ellipse centre x (px)
    coin_cy: int  # ellipse centre y (px)
    coin_a_px: int  # semi-major axis (px)
    coin_b_px: int  # semi-minor axis (px)
    theta_rad: float  # rotation from x-axis (rad)


@dataclass
class CoinInGrooveSpec:
    """Fully specifies one coin-in-groove synthetic image.

    Models the receptionist protocol: the coin stands edge-down in the groove
    with its **face toward the camera**, so the whole disc shows above the tread
    surface. The visible height above the rib is::

        visible_band_px = max(0, (coin_diameter_mm - groove_depth_mm) / mm_per_px)

    (``coin_rim_mm`` is stored for reference only; the depth estimator uses
    ``coin_diameter_mm``.) Attributes are in px or mm as noted.
    """

    seed: int
    size_px: int
    groove_x: int  # left column of groove (px)
    groove_width_px: int  # groove width (px)
    groove_depth_mm: float  # ground-truth depth to recover (mm)
    coin_rim_mm: float  # physical height of coin rim (mm)
    coin_diameter_mm: float  # nominal coin diameter (mm)
    mm_per_px: float  # scale factor (mm per px)


# ---------------------------------------------------------------------------
# Image generators
# ---------------------------------------------------------------------------


def _add_noise(img: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Add seeded Gaussian noise (~2% amplitude) to *img* in-place.

    Parameters
    ----------
    img:
        BGR uint8 image; modified in-place and returned.
    rng:
        Seeded generator — guarantees reproducibility.
    """
    noise = rng.normal(0.0, _NOISE_FRAC * 255.0, img.shape).astype(np.float32)
    noisy = img.astype(np.float32) + noise
    np.clip(noisy, 0, 255, out=noisy)
    img[:] = noisy.astype(np.uint8)
    return img


def generate_coin_on_white(spec: CoinOnWhiteSpec) -> np.ndarray:
    """Generate a BGR uint8 image with a single filled grey ellipse on white.

    The ellipse represents a coin viewed from directly above.  Approximately
    2% Gaussian noise is added using ``spec.seed`` for reproducibility.

    Returns an array of shape ``(spec.size_px, spec.size_px, 3)``.
    """
    rng = np.random.default_rng(spec.seed)
    img = np.full((spec.size_px, spec.size_px, 3), 255, dtype=np.uint8)

    angle_deg = math.degrees(spec.theta_rad)
    # cv2.ellipse takes (cx, cy), (full-axis-x, full-axis-y), rotation in degrees
    cv2.ellipse(
        img,
        center=(spec.coin_cx, spec.coin_cy),
        axes=(spec.coin_a_px, spec.coin_b_px),
        angle=angle_deg,
        startAngle=0,
        endAngle=360,
        color=(140, 140, 140),  # medium grey BGR
        thickness=-1,
    )
    _add_noise(img, rng)
    logger.debug(
        "Generated coin_on_white seed=%d size=%dpx cx=%d cy=%d a=%d b=%d",
        spec.seed,
        spec.size_px,
        spec.coin_cx,
        spec.coin_cy,
        spec.coin_a_px,
        spec.coin_b_px,
    )
    return img


def generate_coin_in_groove(spec: CoinInGrooveSpec) -> np.ndarray:
    """Generate a BGR uint8 image showing a vertical groove with a coin face-on.

    Layout (receptionist protocol: coin edge-down, face toward camera):
    - Light beige background represents the tread ribs.
    - A dark rectangle of width ``spec.groove_width_px`` represents the groove.
    - A light grey circle (the coin disc seen face-on) sits in the groove; its
      **vertical top** is ``visible_band_px`` above the rib row, where
      ``visible_band_px = max(0, (coin_diameter_mm - groove_depth_mm) / mm_per_px)``.

    The rib row is placed ``diameter_mm / mm_per_px`` pixels below the image top
    so the full coin stays inside the frame for any depth in ``_GROOVE_DEPTHS_MM``.
    The groove is guaranteed to be darker than the surrounding tread (sanity
    invariant tested in ``test_synth_fixtures.py``).

    Returns an array of shape ``(spec.size_px, spec.size_px, 3)``.
    """
    rng = np.random.default_rng(spec.seed)
    img = np.full((spec.size_px, spec.size_px, 3), 210, dtype=np.uint8)  # light tread

    gx = spec.groove_x
    gw = spec.groove_width_px

    coin_radius_px = round(spec.coin_diameter_mm / (2.0 * spec.mm_per_px))
    rib_top_y = int(2 * coin_radius_px) + 10  # leave room for the full coin above

    # Groove: dark grey rectangle, from rib_top_y down to the bottom of the image
    img[rib_top_y:, gx : gx + gw] = 50  # dark groove floor/walls

    # Visible band of coin above rib surface
    visible_band_px = max(
        0.0,
        (spec.coin_diameter_mm - spec.groove_depth_mm) / spec.mm_per_px,
    )

    # Coin: full disc (face toward camera), centred horizontally in the groove.
    coin_a_px = coin_radius_px
    coin_b_px = coin_radius_px  # face-on → circular

    coin_top_y = rib_top_y - visible_band_px
    coin_cy = round(coin_top_y + coin_b_px)
    coin_cx = gx + gw // 2

    cv2.ellipse(
        img,
        center=(coin_cx, coin_cy),
        axes=(coin_a_px, coin_b_px),
        angle=0,
        startAngle=0,
        endAngle=360,
        color=(190, 190, 190),  # lighter grey = coin surface
        thickness=-1,
    )
    _add_noise(img, rng)
    logger.debug(
        "Generated coin_in_groove seed=%d depth=%.1fmm visible_band=%.1fpx rib_top_y=%d",
        spec.seed,
        spec.groove_depth_mm,
        visible_band_px,
        rib_top_y,
    )
    return img


# ---------------------------------------------------------------------------
# Ground-truth sidecar helpers
# ---------------------------------------------------------------------------


def _truth_coin_on_white(spec: CoinOnWhiteSpec) -> dict[str, Any]:
    return {
        "type": "coin_on_white",
        "seed": spec.seed,
        "size_px": spec.size_px,
        "cx_px": spec.coin_cx,
        "cy_px": spec.coin_cy,
        "a_px": spec.coin_a_px,
        "b_px": spec.coin_b_px,
        "theta_rad": spec.theta_rad,
    }


def _truth_coin_in_groove(spec: CoinInGrooveSpec) -> dict[str, Any]:
    visible_band_px = max(
        0.0,
        (spec.coin_diameter_mm - spec.groove_depth_mm) / spec.mm_per_px,
    )
    coin_radius_px = round(spec.coin_diameter_mm / (2.0 * spec.mm_per_px))
    rib_top_y_px = int(2 * coin_radius_px) + 10
    coin_a_px = coin_radius_px
    coin_b_px = coin_radius_px  # face-on → circular
    coin_top_y = rib_top_y_px - visible_band_px
    coin_cy = round(coin_top_y + coin_b_px)
    coin_cx = spec.groove_x + spec.groove_width_px // 2
    return {
        "type": "coin_in_groove",
        "seed": spec.seed,
        "size_px": spec.size_px,
        "groove_depth_mm": spec.groove_depth_mm,
        "coin_rim_mm": spec.coin_rim_mm,
        "coin_diameter_mm": spec.coin_diameter_mm,
        "mm_per_px": spec.mm_per_px,
        "groove_x": spec.groove_x,
        "groove_width_px": spec.groove_width_px,
        "rib_top_y_px": rib_top_y_px,
        "visible_band_px": round(visible_band_px, 4),
        "coin_a_px": coin_a_px,
        "coin_b_px": coin_b_px,
        "coin_cx": coin_cx,
        "coin_cy": coin_cy,
    }


# ---------------------------------------------------------------------------
# Fixture set writer
# ---------------------------------------------------------------------------


def write_fixture_set(out_dir: Path) -> list[Path]:
    """Write all 10 synthetic fixture PNGs and their JSON sidecars to *out_dir*.

    Files written:
    - ``coin_on_white_1..5.png`` + ``coin_on_white_1..5.truth.json``
    - ``coin_in_groove_depth_{1.6,3.0,4.0,6.0,8.0}.png`` + same ``.truth.json``

    The function is **deterministic**: re-running with the same specs produces
    byte-identical files (same seed → same RNG stream → same pixels).

    Parameters
    ----------
    out_dir:
        Directory to write into; created if absent.

    Returns
    -------
    list[Path]
        Sorted list of all written PNG paths (10 total).
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    written_pngs: list[Path] = []

    # --- coin-on-white fixtures ---
    for idx, (seed, size_px, cx, cy, a, b, theta) in enumerate(_COIN_ON_WHITE_VARIANTS, start=1):
        spec = CoinOnWhiteSpec(
            seed=seed,
            size_px=size_px,
            coin_cx=cx,
            coin_cy=cy,
            coin_a_px=a,
            coin_b_px=b,
            theta_rad=theta,
        )
        img = generate_coin_on_white(spec)
        png_path = out_dir / f"coin_on_white_{idx}.png"
        json_path = out_dir / f"coin_on_white_{idx}.truth.json"

        # Use imencode for deterministic PNG bytes (no metadata variance)
        ok, buf = cv2.imencode(".png", img)
        if not ok:
            raise RuntimeError(f"cv2.imencode failed for {png_path}")
        png_path.write_bytes(buf.tobytes())

        json_path.write_text(
            json.dumps(_truth_coin_on_white(spec), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        written_pngs.append(png_path)
        logger.info("Wrote %s + sidecar", png_path.name)

    # --- coin-in-groove fixtures ---
    for depth_mm in _GROOVE_DEPTHS_MM:
        seed = _GROOVE_SEED_BASE + int(depth_mm * 10)
        spec_g = CoinInGrooveSpec(
            seed=seed,
            size_px=_GROOVE_SIZE_PX,
            groove_x=_GROOVE_X,
            groove_width_px=_GROOVE_WIDTH_PX,
            groove_depth_mm=depth_mm,
            coin_rim_mm=_COIN_RIM_MM,
            coin_diameter_mm=_COIN_DIAMETER_MM,
            mm_per_px=_MM_PER_PX,
        )
        img = generate_coin_in_groove(spec_g)
        depth_key = f"{depth_mm:.1f}"
        png_path = out_dir / f"coin_in_groove_depth_{depth_key}.png"
        json_path = out_dir / f"coin_in_groove_depth_{depth_key}.truth.json"

        ok, buf = cv2.imencode(".png", img)
        if not ok:
            raise RuntimeError(f"cv2.imencode failed for {png_path}")
        png_path.write_bytes(buf.tobytes())

        json_path.write_text(
            json.dumps(_truth_coin_in_groove(spec_g), indent=2, sort_keys=True),
            encoding="utf-8",
        )
        written_pngs.append(png_path)
        logger.info("Wrote %s + sidecar", png_path.name)

    return sorted(written_pngs)


# ---------------------------------------------------------------------------
# SHA-256 helper (used by tests for byte-identity check)
# ---------------------------------------------------------------------------


def sha256_file(path: Path) -> str:
    """Return hex SHA-256 of the bytes at *path*."""
    return hashlib.sha256(path.read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# __main__ entry point
# ---------------------------------------------------------------------------

if __name__ == "__main__":
    import sys

    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    out = Path(__file__).parent
    pngs = write_fixture_set(out)
    print(f"Wrote {len(pngs)} fixture PNGs to {out}", file=sys.stderr)
