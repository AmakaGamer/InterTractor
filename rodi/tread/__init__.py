"""L3 tread-depth measurement module (B). Real algorithm: not yet implemented (M0 stub)."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from pathlib import Path

from rodi.contracts import Origin, Status, TreadResult, TyrePosition, updated

logger = logging.getLogger(__name__)

# Stub method identifier — will be replaced when the real algorithm lands.
_STUB_METHOD = "stub_m0"


def measure_tread(
    images: Sequence[Path],
    *,
    element_id: str,
    position: TyrePosition | None = None,
) -> TreadResult:
    """Return an UNMEASURABLE result for every input (M0 stub — real algorithm not yet implemented).

    Args:
        images: One or more paths to tyre-tread photographs.
        element_id: Stable identifier for this tyre element (e.g. "tyre_FL").
        position: Optional tyre position on the vehicle.

    Returns:
        A :class:`~rodi.contracts.TreadResult` with ``status=UNMEASURABLE`` and ``confidence=0.0``.
        Never raises; unusable input is reflected in the returned result.
    """
    logger.debug(
        "measure_tread called with %d image(s) for element_id=%r (M0 stub)",
        len(list(images)),
        element_id,
    )
    # Materialise once so we can iterate twice (Sequence may be a generator-like).
    image_list: list[Path] = list(images)

    failed = TreadResult.failed(
        element_id=element_id,
        status=Status.UNMEASURABLE,
        reason="L3 measurement not implemented yet (M0 stub)",
        method=_STUB_METHOD,
        flags=[],
        position=position,
    )
    return updated(failed, origin=Origin.AUTO, source_files=[p.name for p in image_list])
