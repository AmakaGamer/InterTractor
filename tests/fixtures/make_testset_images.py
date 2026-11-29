"""Regenerates the tiny synthetic PNGs of tests/fixtures/testset (flat grey gradients, not real photos)."""

from __future__ import annotations

from pathlib import Path

import numpy as np
from PIL import Image

ROOT = Path(__file__).parent / "testset"
IMAGES = (
    "l2/sidewall_a.png",
    "l2/sidewall_b.png",
    "l3/FL/1.png",
    "l3/FR/1.png",
    # D-044: one photo per groove, zone in the file name
    "l3/RL/inner.png",
    "l3/RL/centre.png",
    "l3/RL/outer.png",
)


def main() -> None:
    for i, rel in enumerate(IMAGES):
        ramp = np.tile(np.linspace(40, 200, 32, dtype=np.uint8) + i * 5, (24, 1))
        path = ROOT / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        Image.fromarray(ramp).save(path)


if __name__ == "__main__":
    main()
