"""Tyre sidewall decoding (levels 1 and 2): lookup tables, parser and DOT handling.

``read_sidewall`` (L2) is deliberately NOT defined here: ``rodi.services`` keeps serving its mock until it exists.
"""

from rodi.tyre.parser import decode_tyre_text, parse_tyre_code, render_normalized
from rodi.tyre.tables import load_kg, speed_kmh

__all__ = ["decode_tyre_text", "load_kg", "parse_tyre_code", "render_normalized", "speed_kmh"]
