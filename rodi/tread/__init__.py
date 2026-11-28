"""L3 tread-depth measurement module (B). Real algorithm: not yet implemented (M0 stub).

The stub still runs the image-quality gate (:mod:`rodi.tread.quality`) on every input so
downstream consumers see honest flags (BLURRY, LOW_RESOLUTION, …) instead of a blanket
``unmeasurable``. When the real measurer lands it will reuse the same gate.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from rodi.contracts import Flag, FlagCode, Origin, Status, TreadResult, TyrePosition, updated
from rodi.errors import InputQualityError
from rodi.tread.quality import QualityReport, check_image

logger = logging.getLogger(__name__)

_STUB_METHOD = "stub_m0"
_STUB_REASON = "L3 measurement not implemented yet (M0 stub)"


def _gate_one(path: Path) -> tuple[QualityReport | None, list[Flag]]:
    """Run the quality gate on one image. On decode failure, return one OBJECT_NOT_FOUND flag."""
    try:
        report = check_image(path)
    except InputQualityError as exc:
        return None, [Flag(code=FlagCode.OBJECT_NOT_FOUND, message=str(exc), field=path.name)]
    return report, list(report.flags)


def _aggregate_flags(flags_per_image: list[list[Flag]]) -> list[Flag]:
    """Deduplicate by (code, field) while preserving first-seen order."""
    seen: set[tuple[FlagCode, str | None]] = set()
    out: list[Flag] = []
    for flags in flags_per_image:
        for flag in flags:
            key = (flag.code, flag.field)
            if key in seen:
                continue
            seen.add(key)
            out.append(flag)
    return out


def measure_tread(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
) -> TreadResult:
    """Return an UNMEASURABLE result; attach quality flags from the input gate (M0 stub).

    Args:
        images: One or more paths to tyre-tread photographs.
        element_id: Stable identifier for this tyre element (e.g. ``"tyre_FL"``).
        position: Optional tyre position on the vehicle.

    Returns:
        A :class:`~rodi.contracts.TreadResult` with ``status=UNMEASURABLE`` and ``confidence=0.0``.
        Flags reflect the per-image quality gate; the ``reason`` distinguishes "no usable photos"
        from "algorithm not implemented yet". Never raises.
    """
    image_list = list(images)
    logger.debug("measure_tread called with %d image(s) for element_id=%r", len(image_list), element_id)

    if not image_list:
        failed = TreadResult.failed(
            element_id=element_id,
            status=Status.UNMEASURABLE,
            reason="no images provided",
            method=_STUB_METHOD,
            position=position,
        )
        return updated(failed, origin=Origin.AUTO, source_files=[])

    flags_per_image: list[list[Flag]] = []
    usable_count = 0
    for path in image_list:
        report, flags = _gate_one(path)
        flags_per_image.append(flags)
        if report is not None and report.usable:
            usable_count += 1

    aggregated = _aggregate_flags(flags_per_image)
    reason = _STUB_REASON if usable_count > 0 else "no usable photos: every image failed the quality gate"

    failed = TreadResult.failed(
        element_id=element_id,
        status=Status.UNMEASURABLE,
        reason=reason,
        method=_STUB_METHOD,
        flags=aggregated,
        position=position,
    )
    return updated(failed, origin=Origin.AUTO, source_files=[p.name for p in image_list])
