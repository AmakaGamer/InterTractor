"""Deterministic placeholder implementations of every module interface in rodi/contracts.py.

Used by rodi/services.py until the real module exists (or when RODI_USE_MOCKS=1). Every mock result has
``origin=mock`` and a ``mock_data`` flag so it can never be mistaken for a measurement. Values vary with the
element id (stable hash) so the UI sees all traffic-light colours and statuses. Any element id containing
``bad`` (e.g. ``FL_bad``) returns ``unmeasurable`` for L2/L3, to exercise the manual-entry path on purpose.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from pathlib import Path

from rodi.contracts import (
    BBox,
    CarPart,
    CarZone,
    Construction,
    DamageItem,
    DamageStatus,
    DamageType,
    DiagramPoint,
    DotCode,
    Evidence,
    Flag,
    FlagCode,
    InspectionKind,
    Meta,
    Origin,
    Severity,
    Side,
    Status,
    TimeRange,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyreMarking,
    TyrePosition,
    TyreSpec,
    VideoInfo,
    WalkaroundResult,
    ZoneDepth,
    updated,
)

MOCK_METHOD = "mock"
_MOCK_FLAG = Flag(code=FlagCode.MOCK_DATA, message="Placeholder value from rodi/mocks.py")


def _seed(*parts: str) -> int:
    return int.from_bytes(hashlib.sha256("|".join(parts).encode()).digest()[:4], "big")


def _forced_failure(element_id: str) -> bool:
    return "bad" in element_id.lower()


def _meta() -> Meta:
    return Meta(method=MOCK_METHOD)


def _spec(raw: str, seed: int) -> TyreSpec:
    year = 2018 + seed % 8
    return TyreSpec(
        raw=raw,
        normalized="205/55 R16 91V",
        width_mm=205,
        aspect_ratio=55,
        construction=Construction.RADIAL,
        rim_in=16,
        load_index=91,
        load_kg=615,
        speed_symbol="V",
        speed_kmh=240,
        markings=[TyreMarking.M_S] if seed % 3 == 0 else [],
        dot=DotCode(raw=f"DOT XXXX XXXX {seed % 52 + 1:02d}{year % 100:02d}", week=seed % 52 + 1, year=year),
    )


def parse_tyre_code(text: str, *, element_id: str) -> TyreCodeResult:
    """Mock L1: always the same size, DOT varies with the element id."""
    return TyreCodeResult(
        level=1,
        element_id=element_id,
        status=Status.OK,
        confidence=0.9,
        flags=[_MOCK_FLAG],
        origin=Origin.MOCK,
        meta=_meta(),
        spec=_spec(text, _seed(element_id)),
        transcription=text,
    )


def read_sidewall(
    images: Sequence[Path], *, element_id: str, position: TyrePosition | None = None
) -> TyreCodeResult:
    """Mock L2: ids containing "bad" and ~1 in 4 others are unmeasurable (manual-entry path)."""
    seed = _seed(element_id, *(p.name for p in images))
    names = [p.name for p in images]
    if seed % 4 == 0 or _forced_failure(element_id):
        failed = TyreCodeResult.failed(
            level=2,
            element_id=element_id,
            status=Status.UNMEASURABLE,
            reason="Mock: sidewall text not readable",
            method=MOCK_METHOD,
            flags=[_MOCK_FLAG, Flag(code=FlagCode.GLARE)],
        )
        return updated(failed, origin=Origin.MOCK, position=position, source_files=names)
    return TyreCodeResult(
        level=2,
        element_id=element_id,
        position=position,
        status=Status.OK,
        confidence=0.8,
        flags=[_MOCK_FLAG],
        origin=Origin.MOCK,
        meta=_meta(),
        spec=_spec("205/55R16 91V", seed),
        transcription="205/55R16 91V",
        source_files=names,
    )


def measure_tread(
    images: Sequence[Path], *, element_id: str, position: TyrePosition | None = None
) -> TreadResult:
    """Mock L3: base depth 1.2-7.9 mm from the hash, small per-zone offsets; "bad" ids -> unmeasurable."""
    if _forced_failure(element_id):
        failed = TreadResult.failed(
            element_id=element_id,
            status=Status.UNMEASURABLE,
            reason="Mock: tread not visible enough to measure",
            method=MOCK_METHOD,
            flags=[_MOCK_FLAG, Flag(code=FlagCode.BLURRY)],
            position=position,
        )
        return updated(failed, origin=Origin.MOCK, source_files=[p.name for p in images])
    seed = _seed(element_id, *(p.name for p in images))
    base_mm = 1.2 + (seed % 68) / 10
    offsets = {TreadZone.INNER: -0.3, TreadZone.CENTRE: 0.0, TreadZone.OUTER: -0.1}
    zones = [
        ZoneDepth(
            zone=zone,
            depth_mm=max(base_mm + off, 0.0),
            uncertainty_mm=0.4,
            confidence=0.7,
            status=Status.OK,
        )
        for zone, off in offsets.items()
    ]
    return TreadResult(
        element_id=element_id,
        position=position,
        status=Status.OK,
        confidence=0.7,
        needs_verification=any(z.near_threshold for z in zones),
        flags=[_MOCK_FLAG],
        origin=Origin.MOCK,
        meta=_meta(),
        zones=zones,
        source_files=[p.name for p in images],
    )


def _damage(
    number: int, zone: CarZone, kind: DamageType, text: str, conf: float, xy: tuple[float, float]
) -> DamageItem:
    status = DamageStatus.CONFIRMED if conf >= 0.7 else DamageStatus.PENDING_VERIFICATION
    t_s = 3.0 * number
    return DamageItem(
        damage_id=f"d{number:02d}",
        number=number,
        zone=zone,
        damage_type=kind,
        description_es=text,
        severity=Severity.MINOR,
        confidence=conf,
        status=status,
        seen=[TimeRange(start_s=t_s, end_s=t_s + 2.0)],
        evidence=[
            Evidence(
                timestamp_s=t_s + 1.0,
                frame_ref=f"mock/frame_{number:02d}.jpg",
                bbox=BBox(x=0.4, y=0.4, w=0.2, h=0.15),
            )
        ],
        diagram=DiagramPoint(x=xy[0], y=xy[1]),
        flags=[_MOCK_FLAG],
        origin=Origin.MOCK,
    )


def analyse_walkaround(
    video: Path, *, element_id: str, kind: InspectionKind = InspectionKind.CHECK_IN
) -> WalkaroundResult:
    """Mock L5: three fixed damages (two confirmed, one pending), RODI-style."""
    damages = [
        _damage(
            1,
            CarZone(part=CarPart.FRONT_BUMPER, side=Side.LEFT, detail_es="esquina"),
            DamageType.SCRATCH,
            "Rayada en la esquina izquierda del paragolpes delantero",
            0.85,
            (0.2, 0.03),
        ),
        _damage(
            2,
            CarZone(part=CarPart.REAR_DOOR, side=Side.RIGHT),
            DamageType.DENT,
            "Abolladura en la puerta trasera derecha",
            0.75,
            (0.95, 0.6),
        ),
        _damage(
            3,
            CarZone(part=CarPart.REAR_WHEEL, side=Side.RIGHT),
            DamageType.SCUFF,
            "Posible rozadura en la llanta trasera derecha",
            0.45,
            (0.92, 0.78),
        ),
    ]
    return WalkaroundResult(
        element_id=element_id,
        kind=kind,
        status=Status.OK,
        confidence=0.7,
        needs_verification=True,
        flags=[_MOCK_FLAG],
        origin=Origin.MOCK,
        meta=_meta(),
        video=VideoInfo(filename=video.name, duration_s=30.0, fps=30.0, width_px=720, height_px=1280),
        damages=damages,
        clean_zones=[CarZone(part=CarPart.BONNET), CarZone(part=CarPart.ROOF)],
        unseen_zones=[CarZone(part=CarPart.SILL, side=Side.LEFT)],
        hero_frame=Evidence(timestamp_s=0.0, frame_ref="mock/hero.jpg"),
    )
