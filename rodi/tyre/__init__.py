"""Tyre sidewall decoding (levels 1 and 2): lookup tables, parser and DOT handling.

``read_sidewall`` (L2) lives in ``rodi.tyre.sidewall`` and is exported here lazily so that importing this package
never imports cv2 (the image code is loaded on the first call).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from rodi.contracts import TyreCodeResult, TyrePosition
from rodi.tyre.parser import decode_tyre_text, parse_tyre_code, render_normalized
from rodi.tyre.tables import load_kg, speed_kmh


def read_sidewall(
    images: Sequence[Path], *, element_id: str, position: TyrePosition | None = None
) -> TyreCodeResult:
    """L2 entry point (``rodi.contracts.SidewallReader``); see ``rodi.tyre.sidewall.read_sidewall``."""
    from rodi.tyre.sidewall import read_sidewall as _read_sidewall

    return _read_sidewall(images, element_id=element_id, position=position)


__all__ = [
    "decode_tyre_text",
    "load_kg",
    "parse_tyre_code",
    "read_sidewall",
    "render_normalized",
    "speed_kmh",
]
