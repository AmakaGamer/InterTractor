"""Server-side construction of manual (receptionist-typed) tyre values (slot C).

The client only sends typed fields. Everything else (origin, meta, uncertainty, derived verdicts) is built here
with the contract constructors, so a manual value can never carry mock/auto traceability from a client copy.
"""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from rodi.contracts import (
    MAX_PLAUSIBLE_DEPTH_MM,
    ZONE_ORDER,
    Flag,
    FlagCode,
    Meta,
    Origin,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyrePosition,
    ZoneDepth,
    updated,
)

MANUAL_METHOD = "manual"
# A typed value is the receptionist's statement, not an estimate; its uncertainty is carried by uncertainty_mm.
MANUAL_CONFIDENCE = 1.0
MAX_TYRE_TEXT_CHARS = 80  # L1 input is one sidewall line such as '205/55 R16 91V DOT 2319'; guess


class ManualTreadRequest(BaseModel):
    """Depths read with a gauge, one per zone (mm)."""

    model_config = ConfigDict(extra="forbid")

    inner_mm: float = Field(ge=0.0, le=MAX_PLAUSIBLE_DEPTH_MM)
    centre_mm: float = Field(ge=0.0, le=MAX_PLAUSIBLE_DEPTH_MM)
    outer_mm: float = Field(ge=0.0, le=MAX_PLAUSIBLE_DEPTH_MM)


class ManualSidewallRequest(BaseModel):
    """The sidewall line typed by hand; the server parses it."""

    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_TYRE_TEXT_CHARS)


def build_manual_tread(
    request: ManualTreadRequest,
    *,
    element_id: str,
    position: TyrePosition,
    uncertainty_mm: float,
    now: datetime,
) -> TreadResult:
    """Tread result from three typed depths. ``needs_verification`` is set when a zone interval crosses a
    traffic-light threshold (same rule the contract enforces)."""
    depths_mm = {
        TreadZone.INNER: request.inner_mm,
        TreadZone.CENTRE: request.centre_mm,
        TreadZone.OUTER: request.outer_mm,
    }
    zones = [
        ZoneDepth(
            zone=zone,
            depth_mm=depths_mm[zone],
            uncertainty_mm=uncertainty_mm,
            confidence=MANUAL_CONFIDENCE,
            status=Status.OK,
        )
        for zone in ZONE_ORDER
    ]
    near = any(z.near_threshold for z in zones)
    flags = [Flag(code=FlagCode.NEAR_THRESHOLD, message="typed depth is near a traffic-light threshold")]
    return TreadResult(
        element_id=element_id,
        position=position,
        status=Status.OK,
        confidence=MANUAL_CONFIDENCE,
        needs_verification=near,
        flags=flags if near else [],
        origin=Origin.MANUAL,
        meta=Meta(method=MANUAL_METHOD, created_at=now),
        zones=zones,
    )


def is_mock_result(result: TyreCodeResult) -> bool:
    return result.origin is Origin.MOCK or any(f.code is FlagCode.MOCK_DATA for f in result.flags)


def build_manual_sidewall(
    parsed: TyreCodeResult, *, text: str, element_id: str, position: TyrePosition, now: datetime
) -> TyreCodeResult:
    """Manual sidewall from a real parse of the typed text: keeps the parser's evidence (spec, confidence, flags)
    but gets a fresh manual ``Meta``. Callers must reject mock/failed parses first."""
    return updated(
        parsed,
        element_id=element_id,
        position=position,
        origin=Origin.MANUAL,
        meta=Meta(method=MANUAL_METHOD, created_at=now),
        transcription=text,
        source_files=[],
    )
