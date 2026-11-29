"""L3 tread-depth measurement module (B).

Delegates to :mod:`rodi.tread.measure` which orchestrates stages 1-7.
The quality gate is integrated within that module; this file is kept thin
so the public signature remains stable.
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

from rodi.contracts import TreadResult, TreadZone, TyrePosition
from rodi.tread.measure import measure_tread as _measure_tread

__all__ = ["measure_tread"]


def measure_tread(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
    zone_hint: TreadZone | None = None,
    zones: Sequence[TreadZone | str | None] | None = None,
) -> TreadResult:
    """Return a :class:`~rodi.contracts.TreadResult` for one tyre.

    Args:
        images: One or more paths to tyre-tread photographs.
        element_id: Stable identifier for this tyre element (e.g. ``"tyre_FL"``).
        position: Optional tyre position on the vehicle.
        zone_hint: If set, the capture flow's known target zone; coins are
            assigned to this zone instead of the image-thirds heuristic.
        zones: One zone per image, parallel to ``images`` (D-043); wins over
            ``zone_hint`` and the filename suffix. Wrong length -> ignored with a flag.

    Returns:
        A :class:`~rodi.contracts.TreadResult`; never raises.
    """
    return _measure_tread(images, element_id=element_id, position=position, zone_hint=zone_hint, zones=zones)
