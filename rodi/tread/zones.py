"""Zone assignment for L3 tread-depth pipeline (stage 4).

Maps detected grooves onto the three canonical tread zones based on
horizontal position within the frame.

Zone definitions (from docs/capture-protocol.md §3):
  inner  = left third  [0, w/3)        — towards the car's centreline
  centre = middle third [w/3, 2w/3)
  outer  = right third  [2w/3, w]       — facing outward

Tie-break rule: when two grooves fall in the same third, the one whose
x-centre is closer to that third's centroid wins; in case of equal
distance (exact tie), the groove with the smaller index wins (leftmost
first, matching the sorted input from stage 3).
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

from rodi.contracts import TreadZone
from rodi.tread.types import Groove

logger = logging.getLogger(__name__)

# Ordered left-to-right, matching ZONE_ORDER in contracts.py.
_ZONES_LR: tuple[TreadZone, ...] = (TreadZone.INNER, TreadZone.CENTRE, TreadZone.OUTER)


def _groove_x_centre(groove: Groove) -> float:
    """Return the horizontal midpoint of a groove's centreline axis."""
    return (groove.axis_p1[0] + groove.axis_p2[0]) / 2.0


def _third_centroid(zone_idx: int, image_width: int) -> float:
    """Return the x-coordinate of the centroid of one image third (0-indexed)."""
    third: float = image_width / 3.0
    return third * zone_idx + third / 2.0


def assign_zones(grooves: list[Groove], image_width: int) -> dict[TreadZone, Groove]:
    """Assign grooves to canonical tread zones based on horizontal position.

    Parameters
    ----------
    grooves:
        Groove candidates from stage 3, sorted left-to-right by column index.
        Each groove's x-centre is computed from ``axis_p1`` / ``axis_p2``.
    image_width:
        Full frame width in pixels (> 0).

    Returns
    -------
    dict[TreadZone, Groove]
        Keys from ``TreadZone``; values are elements of ``grooves``.  When
        fewer than three grooves are available the dict may be partial.
        Returns ``{}`` for an empty input.

    Zone boundaries (w = image_width):
        inner  = [0, w/3)
        centre = [w/3, 2w/3)
        outer  = [2w/3, w]

    Selection rules:
        >= 3 grooves: all three zones are assigned.  For each zone pick the
        groove whose x-centre is nearest to that zone's third-centroid.
        Each groove may be assigned to at most one zone (greedy left-to-right).

        < 3 grooves: each groove is placed in the third its x-centre falls
        into; if two grooves share a third, the one nearer the third's
        centroid wins (tie on distance → lower groove index).
    """
    if not grooves:
        return {}

    if image_width <= 0:
        raise ValueError(f"image_width must be positive, got {image_width}")

    if len(grooves) >= 3:
        return _assign_three_or_more(grooves, image_width)
    return _assign_fewer_than_three(grooves, image_width)


def _assign_three_or_more(grooves: list[Groove], image_width: int) -> dict[TreadZone, Groove]:
    """Pick the best groove for each zone when >= 3 candidates are available."""
    result: dict[TreadZone, Groove] = {}
    used_indices: set[int] = set()

    for zone_idx, zone in enumerate(_ZONES_LR):
        centroid = _third_centroid(zone_idx, image_width)
        best: Groove | None = None
        best_dist = float("inf")
        for g in grooves:
            if id(g) in used_indices:
                continue
            dist = abs(_groove_x_centre(g) - centroid)
            # Tie-break: prefer the groove with the smaller .index (leftmost).
            if dist < best_dist or (dist == best_dist and best is not None and g.index < best.index):
                best = g
                best_dist = dist
        if best is not None:
            result[zone] = best
            used_indices.add(id(best))

    return result


def _assign_fewer_than_three(grooves: list[Groove], image_width: int) -> dict[TreadZone, Groove]:
    """Assign 1 or 2 grooves to whichever third they fall into."""
    # Map each zone to candidate grooves whose x-centre falls within that third.
    zone_candidates: dict[TreadZone, list[Groove]] = {z: [] for z in _ZONES_LR}

    third: float = image_width / 3.0

    for g in grooves:
        x = _groove_x_centre(g)
        if x < third:
            zone_candidates[TreadZone.INNER].append(g)
        elif x < 2.0 * third:
            zone_candidates[TreadZone.CENTRE].append(g)
        else:
            zone_candidates[TreadZone.OUTER].append(g)

    result: dict[TreadZone, Groove] = {}
    for zone_idx, zone in enumerate(_ZONES_LR):
        candidates = zone_candidates[zone]
        if not candidates:
            continue
        centroid = _third_centroid(zone_idx, image_width)
        # Pick nearest to centroid; tie-break by groove index (ascending).
        winner = min(
            candidates,
            key=lambda g: (abs(_groove_x_centre(g) - centroid), g.index),
        )
        result[zone] = winner

    return result


# ---------------------------------------------------------------------------
# Zone tags supplied by the caller (D-044): per-photo zone, filename suffix
# ---------------------------------------------------------------------------

# Accepted spellings: the ``labels.csv`` zone spellings (``rodi.scoring.ZONE_ALIASES``), which the CLI also uses
# for file names (``inner.jpg``, ``FL_inner.jpg``, ``FL-mid.jpg``). Numeric/letter suffixes carry no zone.
_ZONE_ALIASES: dict[str, TreadZone] = {
    "inner": TreadZone.INNER,
    "in": TreadZone.INNER,
    "int": TreadZone.INNER,
    "interior": TreadZone.INNER,
    "centre": TreadZone.CENTRE,
    "center": TreadZone.CENTRE,
    "mid": TreadZone.CENTRE,
    "middle": TreadZone.CENTRE,
    "outer": TreadZone.OUTER,
    "out": TreadZone.OUTER,
    "ext": TreadZone.OUTER,
    "exterior": TreadZone.OUTER,
}


def parse_zone(value: object) -> TreadZone | None:
    """``TreadZone`` or an accepted spelling (case/whitespace-insensitive) -> zone; anything else -> None."""
    if isinstance(value, TreadZone):
        return value
    if not isinstance(value, str):
        return None
    return _ZONE_ALIASES.get(value.strip().lower())


def zone_from_filename(path: Path) -> TreadZone | None:
    """Zone from the last ``_``/``-`` token of the file stem (``inner.jpg``, ``FL_inner.jpg`` -> INNER), else None."""
    return parse_zone(re.split(r"[_-]", path.stem)[-1])
