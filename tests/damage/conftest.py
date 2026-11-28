"""Synthetic video factory for damage tests (no RODI data)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import cv2
import numpy as np
import pytest

VideoFactory = Callable[..., Path]


def _scene(shift_px: int, width_px: int, height_px: int) -> np.ndarray:
    """Textured scene that changes a lot with ``shift_px`` (deterministic)."""
    rng = np.random.default_rng(shift_px)
    base = rng.integers(0, 256, (height_px // 8, width_px // 8), dtype=np.uint8)
    img = cv2.resize(base, (width_px, height_px), interpolation=cv2.INTER_NEAREST)
    return cv2.cvtColor(img, cv2.COLOR_GRAY2BGR)


@pytest.fixture
def make_video(tmp_path: Path) -> VideoFactory:
    """make_video(duration_s, fps, size=(480, 320), blur=(t0, t1), static=(t0, t1), brightness=None, name=...)."""

    def _make(
        duration_s: float = 12.0,
        fps: int = 10,
        size: tuple[int, int] = (480, 320),
        blur: tuple[float, float] | None = None,
        static: tuple[float, float] | None = None,
        brightness: float | None = None,
        name: str = "v.mp4",
    ) -> Path:
        path = tmp_path / name
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"mp4v"), fps, size)
        assert writer.isOpened()
        # a new scene every 0.5 s so each 1 s window differs from the last
        for i in range(int(duration_s * fps)):
            t = i / fps
            if static and static[0] <= t < static[1]:
                frame = _scene(int(static[0] * 2) + 1000, *size)
            else:
                frame = _scene(int(t * 2), *size)
            if blur and blur[0] <= t < blur[1]:
                frame = cv2.GaussianBlur(frame, (0, 0), 6)
            if brightness is not None:
                frame = np.full_like(frame, int(brightness))
            writer.write(frame)
        writer.release()
        return path

    return _make
