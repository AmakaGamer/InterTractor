"""Tyre load-index and speed-symbol lookup tables (single source of truth).

Sources:
- Load index 60-79 and speed symbols: https://www.tyreleader.ie/tyres-advices/car-tyres-load-and-speed-indexes
- Load index 70-130 cross-checked against the UK MOT inspection manual, Appendix B
  (https://gov.uk/guidance/mot-inspection-manual-for-private-passenger-and-light-commercial-vehicles/appendix-b-tyre-load-index-tables),
  which lists the load of a twin-fitment pair (2 x single tyre).
- Slide values: ``.claude/rules/level-1-2-sidewall.md`` (RODI challenge slides, 80-110).
- Standards: ETRTO / ISO 4000 / ECE R54.
"""

from __future__ import annotations

from typing import Final

LOAD_INDEX_MIN: Final[int] = 60
LOAD_INDEX_MAX: Final[int] = 130

# Single-tyre maximum load in kg per load index (ETRTO / ISO 4000).
LOAD_INDEX_KG: Final[dict[int, int]] = {
    60: 250, 61: 257, 62: 265, 63: 272, 64: 280, 65: 290, 66: 300, 67: 307, 68: 315, 69: 325,
    70: 335, 71: 345, 72: 355, 73: 365, 74: 375, 75: 387, 76: 400, 77: 412, 78: 425, 79: 437,
    80: 450, 81: 462, 82: 475, 83: 487, 84: 500, 85: 515, 86: 530, 87: 545, 88: 560, 89: 580,
    90: 600, 91: 615, 92: 630, 93: 650, 94: 670, 95: 690, 96: 710, 97: 730, 98: 750, 99: 775,
    100: 800, 101: 825, 102: 850, 103: 875, 104: 900, 105: 925, 106: 950, 107: 975, 108: 1000,
    109: 1030, 110: 1060, 111: 1090, 112: 1120, 113: 1150, 114: 1180, 115: 1215, 116: 1250,
    117: 1285, 118: 1320, 119: 1360, 120: 1400, 121: 1450, 122: 1500, 123: 1550, 124: 1600,
    125: 1650, 126: 1700, 127: 1750, 128: 1800, 129: 1850, 130: 1900,
}  # fmt: skip

# Maximum speed in km/h per speed symbol. Note H (210) ranks between U (200) and V (240).
SPEED_KMH: Final[dict[str, int]] = {
    "A1": 5, "A2": 10, "A3": 15, "A4": 20, "A5": 25, "A6": 30, "A7": 35, "A8": 40,
    "B": 50, "C": 60, "D": 65, "E": 70, "F": 80, "G": 90, "J": 100, "K": 110,
    "L": 120, "M": 130, "N": 140, "P": 150, "Q": 160, "R": 170, "S": 180, "T": 190,
    "U": 200, "H": 210, "V": 240, "W": 270, "Y": 300,
}  # fmt: skip

# Symbols ordered by ascending speed rating (for consistency checks); rank is the position.
SPEED_RANK: Final[dict[str, int]] = {
    symbol: rank for rank, symbol in enumerate(sorted(SPEED_KMH, key=lambda s: SPEED_KMH[s]))
}

# "ZR" marks a tyre rated above 240 km/h (ETRTO); the speed is a minimum, not the rating.
ZR_MIN_KMH: Final[int] = 240
# "(Y)" in parentheses marks a tyre rated above 300 km/h; the speed is a minimum.
Y_PAREN_MIN_KMH: Final[int] = 300


def load_kg(index: int) -> int | None:
    """Return the single-tyre load in kg for a load index, or None when outside 60-130."""
    return LOAD_INDEX_KG.get(index)


def speed_kmh(symbol: str) -> int | None:
    """Return the speed in km/h for a speed symbol (case-insensitive), or None if unknown."""
    return SPEED_KMH.get(symbol.strip().upper())
