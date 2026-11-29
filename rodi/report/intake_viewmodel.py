"""L5 intake-sheet view-model: ``Inspection`` -> fully localised (Spanish) ``IntakeView``.

PDF, JSON and the app preview render this one model. Honesty rules: rejected detections are excluded and
counted in a transparency line; engine ``pending_verification`` stays "Pendiente de verificar" unless reception
accepted it; a failed walk-around never prints "sin desperfectos"; confidence is shown in words only; mock data
is announced by a banner. Pin numbers are the engine's ``DamageItem.number`` and stay stable after rejects.
Customer name, plate and signature are never logged; the signature bytes are not part of the view.
"""

from __future__ import annotations

import enum
import hashlib
import json
import logging
import math
import zoneinfo
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, tzinfo
from typing import Final

from pydantic import BaseModel, ConfigDict

from rodi.contracts import (
    BBox,
    CarZone,
    DamageItem,
    DamageStatus,
    Evidence,
    FlagCode,
    Inspection,
    Origin,
    ReviewDecision,
    Severity,
    Status,
    TimeRange,
    WalkaroundResult,
)
from rodi.damage.zones import DAMAGE_LABEL_ES, diagram_point, zone_label_es
from rodi.errors import RodiError
from rodi.report.intake_strings import ti
from rodi.report.recommend import LOW_CONFIDENCE_BELOW
from rodi.report.strings import t
from rodi.report.viewmodel import (
    _REPORT_TZ_NAME,
    CONFIDENCE_MEASURED_FROM,
    ReportBranding,
    _fallback_madrid_tz,
    local_date_text,
)

logger = logging.getLogger(__name__)

# Minimum pin separation in diagram unit coordinates (x, y): about one pin diameter (5 mm) on a 74 x 51 mm
# diagram box. A layout guess owned by C; S3 may pass other values to ``spread_pins``.
PIN_MIN_SEP_X: Final = 0.07
PIN_MIN_SEP_Y: Final = 0.10
_SPREAD_RINGS: Final = (1.0, 1.5, 2.0, 3.0)  # multiples of the minimum separation
_SPREAD_DIRECTIONS: Final = 8
_EN_DASH: Final = chr(0x2013)
_UNUSABLE: Final = (Status.UNMEASURABLE, Status.ERROR)
_SEVERITY_KEY: Final = {
    Severity.MINOR: "severity_minor",
    Severity.MODERATE: "severity_moderate",
    Severity.SEVERE: "severity_severe",
}


class IntakeError(RodiError):
    """The intake sheet cannot be produced for this inspection."""


class NoWalkaround(IntakeError):
    """The inspection has no walk-around result (API: 409 ``no_walkaround``)."""


class WalkaroundUnusable(IntakeError):
    """The walk-around is unmeasurable/errored; never print an empty sheet (API: 409 ``walkaround_unusable``)."""


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class RowStatus(enum.StrEnum):
    CONFIRMED = "confirmed"
    PENDING = "pending"


class SigState(enum.StrEnum):
    UNSIGNED = "unsigned"
    SIGNED = "signed"
    STALE = "stale"  # signed an older version of the sheet


@dataclass(frozen=True)
class ConformityInfo:
    """What the view needs from the stored conformity record (never the signature image)."""

    signed_at: datetime
    sheet_fingerprint: str
    customer_name: str | None = None
    receptionist_name: str | None = None
    observations: str | None = None
    accepted_pending: bool = False


class InfoField(_View):
    label: str
    value: str | None  # None -> blank line to fill by hand


class Pin(_View):
    number: int
    x: float  # 0 = car's left .. 1 = right
    y: float  # 0 = front .. 1 = rear
    status: RowStatus


class IntakeRow(_View):
    number: int
    damage_id: str
    zone_text: str
    damage_text: str
    status: RowStatus
    status_label: str
    description: str
    severity_text: str | None
    reliability_text: str
    seen_text: str | None
    pending_explain: str | None
    review_note: str | None
    overview_ref: str | None
    crop_ref: str | None
    bbox: BBox | None
    has_pin: bool


class ConformityBlock(_View):
    state: SigState
    state_text: str | None  # "Pendiente de firma" / stale sentence; None when signed
    needs_pending_tick: bool
    accepted_pending: bool
    customer_name: str | None
    receptionist_name: str | None
    observations: str | None
    signed_at_text: str | None


class IntakeView(_View):
    title: str
    workshop_name: str
    date_text: str
    plate: str | None
    fields: list[InfoField]
    is_mock: bool
    mock_banner: str | None
    summary: str
    inconclusive_note: str | None
    rows: list[IntakeRow]
    pins: list[Pin]
    hero_ref: str | None
    clean_line: str | None
    unseen_line: str | None
    discarded_line: str | None
    discarded_count: int
    no_pin_note: str | None
    conformity: ConformityBlock
    sheet_fingerprint: str
    footer: str


def effective_status(item: DamageItem) -> RowStatus | None:
    """Status the sheet shows; ``None`` for a rejected item (excluded). Accepted/manual -> confirmed."""
    if item.review is ReviewDecision.REJECTED:
        return None
    if item.review is ReviewDecision.ACCEPTED or item.origin is Origin.MANUAL:
        return RowStatus.CONFIRMED
    if item.status is DamageStatus.CONFIRMED:
        return RowStatus.CONFIRMED
    return RowStatus.PENDING


def _zone_key(zone: CarZone) -> list[str | None]:
    return [zone.part.value, zone.side.value if zone.side else None, zone.detail_es]


def _evidence_key(evidence: Evidence | None) -> list[str | None] | None:
    if evidence is None:
        return None
    return [evidence.frame_ref, evidence.crop_ref]


def _row_key(item: DamageItem, status: RowStatus) -> list[object]:
    return [
        item.damage_id,
        item.number,
        _zone_key(item.zone),
        item.damage_type.value,
        status.value,
        item.description_es.strip(),
        item.severity.value,
        [_evidence_key(e) for e in item.evidence],
        (item.review_note or "").strip(),  # printed on the sheet, so part of what is signed
    ]


def sheet_fingerprint(walkaround: WalkaroundResult) -> str:
    """sha256 of everything the customer signs: shown rows (id, number, zone, type, effective status, description,
    severity, evidence refs, review note), clean/unseen zones, walk-around status, video identity and hero frame.

    Confidence wording is not included (derived from the fields above).
    """
    rows = [
        _row_key(item, status)
        for item in sorted(walkaround.damages, key=lambda d: (d.number, d.damage_id))
        if (status := effective_status(item)) is not None
    ]
    video = walkaround.video
    payload = {
        "rows": rows,
        "clean": [_zone_key(z) for z in walkaround.clean_zones],
        "unseen": [_zone_key(z) for z in walkaround.unseen_zones],
        "status": walkaround.status.value,
        "element_id": walkaround.element_id,
        "video": [video.filename, video.duration_s] if video else None,
        "hero": _evidence_key(walkaround.hero_frame),
    }
    return hashlib.sha256(json.dumps(payload, separators=(",", ":"), sort_keys=True).encode()).hexdigest()


def _fits(
    point: tuple[float, float], placed: Sequence[tuple[float, float]], sep: tuple[float, float]
) -> bool:
    return all(math.hypot((point[0] - p[0]) / sep[0], (point[1] - p[1]) / sep[1]) >= 1.0 for p in placed)


def _candidates(origin: tuple[float, float], sep: tuple[float, float]) -> list[tuple[float, float]]:
    out: list[tuple[float, float]] = []
    for ring in _SPREAD_RINGS:
        for k in range(_SPREAD_DIRECTIONS):
            angle = 2 * math.pi * k / _SPREAD_DIRECTIONS
            x = origin[0] + ring * sep[0] * math.cos(angle)
            y = origin[1] + ring * sep[1] * math.sin(angle)
            if 0.0 <= x <= 1.0 and 0.0 <= y <= 1.0:
                out.append((round(x, 4), round(y, 4)))
    return out


def spread_pins(
    points: Sequence[tuple[float, float]], sep_x: float = PIN_MIN_SEP_X, sep_y: float = PIN_MIN_SEP_Y
) -> list[tuple[float, float]]:
    """Move overlapping pins apart, in input order and deterministically; results stay inside [0, 1].

    A pin that overlaps an earlier one takes the nearest free ring slot; if none is free it stays in place.
    """
    sep = (sep_x, sep_y)
    placed: list[tuple[float, float]] = []
    for x, y in points:
        point = (min(max(x, 0.0), 1.0), min(max(y, 0.0), 1.0))
        if not _fits(point, placed, sep):
            point = next((c for c in _candidates(point, sep) if _fits(c, placed, sep)), point)
        placed.append(point)
    return placed


def _clock(seconds: float) -> str:
    whole = int(seconds)
    return f"{whole // 60}:{whole % 60:02d}"


def _seen_text(item: DamageItem) -> str | None:
    if item.seen_whole_video:
        return ti("seen_whole")
    if not item.seen:
        return None
    ordered: list[TimeRange] = sorted(item.seen, key=lambda r: (r.start_s, r.end_s))
    first = ordered[0]
    ranges = f"{_clock(first.start_s)}{_EN_DASH}{_clock(first.end_s)}"
    if len(ordered) > 1:
        ranges = ti("seen_more", ranges=ranges)
    return ti("seen_range", ranges=ranges)


def _reliability_text(item: DamageItem) -> str:
    if item.origin is Origin.MANUAL:
        return ti("reliability_manual")
    if item.review is ReviewDecision.ACCEPTED:
        return ti("reliability_accepted")
    if item.confidence >= CONFIDENCE_MEASURED_FROM:
        return ti("reliability_high")
    if item.confidence >= LOW_CONFIDENCE_BELOW:
        return ti("reliability_medium")
    return ti("reliability_low")


def _status_label(status: RowStatus) -> str:
    return ti("status_confirmed" if status is RowStatus.CONFIRMED else "status_pending")


def _row(item: DamageItem, status: RowStatus, has_pin: bool) -> IntakeRow:
    best = item.evidence[0] if item.evidence else None
    note = (item.review_note or "").strip()
    return IntakeRow(
        number=item.number,
        damage_id=item.damage_id,
        zone_text=zone_label_es(item.zone).capitalize(),
        damage_text=DAMAGE_LABEL_ES[item.damage_type].capitalize(),
        status=status,
        status_label=_status_label(status),
        description=item.description_es.strip(),
        severity_text=ti(_SEVERITY_KEY[item.severity]) if item.severity in _SEVERITY_KEY else None,
        reliability_text=_reliability_text(item),
        seen_text=_seen_text(item),
        pending_explain=ti("pending_explain") if status is RowStatus.PENDING else None,
        review_note=ti("review_note", text=note) if note else None,
        overview_ref=best.frame_ref if best else None,
        crop_ref=best.crop_ref if best else None,
        bbox=best.bbox if best else None,
        has_pin=has_pin,
    )


def _pin_point(item: DamageItem) -> tuple[float, float] | None:
    point = item.diagram or diagram_point(item.zone)
    return (point.x, point.y) if point is not None else None


def _plural(n: int, one: str, many: str) -> str:
    return ti(one) if n == 1 else ti(many, n=n)


def _summary(n_confirmed: int, n_pending: int) -> str:
    parts: list[str] = []
    if n_confirmed:
        parts.append(_plural(n_confirmed, "confirmed_one", "confirmed_many"))
    if n_pending:
        parts.append(_plural(n_pending, "pending_one", "pending_many"))
    split = ti("and", a=parts[0], b=parts[1]) if len(parts) == 2 else parts[0]
    n_text = _plural(n_confirmed + n_pending, "damage_one", "damage_many")
    return ti("summary_some", n_text=n_text, split=split)


def _zones_text(zones: Sequence[CarZone], exclude: set[tuple[str, str | None]]) -> str | None:
    labels: list[str] = []
    for zone in zones:
        key = (zone.part.value, zone.side.value if zone.side else None)
        label = zone_label_es(zone)
        if key not in exclude and label not in labels:
            labels.append(label)
    return ", ".join(labels) if labels else None


def _numbers(numbers: Sequence[int]) -> str:
    return ", ".join(str(n) for n in sorted(numbers))


def _discarded_line(numbers: Sequence[int]) -> str | None:
    if not numbers:
        return None
    if len(numbers) == 1:
        return ti("discarded_one", numbers=_numbers(numbers))
    return ti("discarded_many", n=len(numbers), numbers=_numbers(numbers))


def _is_mock(walkaround: WalkaroundResult) -> bool:
    if walkaround.origin is Origin.MOCK or any(f.code is FlagCode.MOCK_DATA for f in walkaround.flags):
        return True
    return any(
        d.origin is Origin.MOCK or any(f.code is FlagCode.MOCK_DATA for f in d.flags)
        for d in walkaround.damages
    )


def _local_time_text(moment: datetime) -> str:
    """HH:MM in Europe/Madrid (naive datetimes are taken as UTC)."""
    moment_utc = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    try:
        zone: tzinfo = zoneinfo.ZoneInfo(_REPORT_TZ_NAME)
    except zoneinfo.ZoneInfoNotFoundError:  # Windows without the tzdata package
        zone = _fallback_madrid_tz(moment_utc)
    return moment_utc.astimezone(zone).strftime("%H:%M")


def _conformity_block(
    conformity: ConformityInfo | None, fingerprint: str, needs_pending_tick: bool
) -> ConformityBlock:
    if conformity is None:
        return ConformityBlock(
            state=SigState.UNSIGNED,
            state_text=ti("unsigned"),
            needs_pending_tick=needs_pending_tick,
            accepted_pending=False,
            customer_name=None,
            receptionist_name=None,
            observations=None,
            signed_at_text=None,
        )
    signed = conformity.sheet_fingerprint == fingerprint
    when = f"{local_date_text(conformity.signed_at)} {_local_time_text(conformity.signed_at)}"
    return ConformityBlock(
        state=SigState.SIGNED if signed else SigState.STALE,
        state_text=None if signed else ti("stale"),
        needs_pending_tick=needs_pending_tick,
        accepted_pending=conformity.accepted_pending and signed,
        # Customer words are printed only while they belong to the sheet the customer signed.
        customer_name=(conformity.customer_name or None) if signed else None,
        receptionist_name=conformity.receptionist_name or None,
        observations=(conformity.observations or None) if signed else None,
        signed_at_text=when if signed else None,
    )


def _info_fields(
    inspection: Inspection, workshop: str, date_text: str, customer: str | None
) -> list[InfoField]:
    vehicle = inspection.vehicle
    km = ti("mileage_value", km=vehicle.mileage_km) if vehicle.mileage_km is not None else None
    return [
        InfoField(label=ti("plate"), value=vehicle.plate or None),
        InfoField(label=ti("date"), value=date_text),
        InfoField(label=ti("vehicle"), value=vehicle.make_model or None),
        InfoField(label=ti("order_number"), value=vehicle.order_number or None),
        InfoField(label=ti("colour"), value=vehicle.colour or None),
        InfoField(label=ti("mileage"), value=km),
        InfoField(label=ti("customer"), value=customer),
        InfoField(label=ti("centre"), value=workshop),
    ]


def _usable_walkaround(inspection: Inspection) -> WalkaroundResult:
    walkaround = inspection.walkaround
    if walkaround is None:
        raise NoWalkaround("inspection has no walk-around")
    if walkaround.status in _UNUSABLE:
        raise WalkaroundUnusable("walk-around could not be completed")
    return walkaround


def _build_pins(
    shown: Sequence[tuple[DamageItem, RowStatus]], points: Sequence[tuple[float, float] | None]
) -> list[Pin]:
    placeable = [(item, status, p) for (item, status), p in zip(shown, points, strict=True) if p is not None]
    spread = spread_pins([p for _, _, p in placeable])
    return [
        Pin(number=item.number, x=round(x, 4), y=round(y, 4), status=status)
        for (item, status, _), (x, y) in zip(placeable, spread, strict=True)
    ]


def build_intake_view(
    inspection: Inspection, conformity: ConformityInfo | None = None, branding: ReportBranding | None = None
) -> IntakeView:
    """Build the sheet; rejected items are excluded. Raises NoWalkaround / WalkaroundUnusable (never an empty sheet)."""
    walkaround = _usable_walkaround(inspection)
    brand = branding or ReportBranding()
    workshop = brand.workshop_name or ti("workshop_default")
    items = sorted(walkaround.damages, key=lambda d: (d.number, d.damage_id))
    shown = [(i, s) for i in items if (s := effective_status(i)) is not None]
    discarded = [i.number for i in items if i.review is ReviewDecision.REJECTED]
    points = [_pin_point(i) for i, _ in shown]
    pins = _build_pins(shown, points)
    rows = [_row(i, s, p is not None) for (i, s), p in zip(shown, points, strict=True)]
    n_confirmed = sum(1 for _, s in shown if s is RowStatus.CONFIRMED)
    n_pending = len(shown) - n_confirmed
    inconclusive = walkaround.status is Status.LOW_CONFIDENCE
    shown_zones = {(i.zone.part.value, i.zone.side.value if i.zone.side else None) for i, _ in shown}
    clean = _zones_text(walkaround.clean_zones, shown_zones)
    unseen = _zones_text(walkaround.unseen_zones, set())
    if shown:
        summary = _summary(n_confirmed, n_pending)
    elif inconclusive:
        summary = ti("summary_inconclusive")
    else:  # never claim a clean vehicle when some zones could not be reviewed
        summary = ti("summary_none_partial" if unseen else "summary_none")
    no_pin = [r.number for r in rows if not r.has_pin]
    fingerprint = sheet_fingerprint(walkaround)
    mock = _is_mock(walkaround)
    date_text = local_date_text(inspection.created_at)
    conformity_block = _conformity_block(conformity, fingerprint, n_pending > 0)
    customer = conformity_block.customer_name
    logger.debug("intake view built: rows=%d discarded=%d mock=%s", len(rows), len(discarded), mock)
    return IntakeView(
        title=ti("title"),
        workshop_name=workshop,
        date_text=date_text,
        plate=inspection.vehicle.plate or None,
        fields=_info_fields(inspection, workshop, date_text, customer),
        is_mock=mock,
        mock_banner=t("es", "mock_banner") if mock else None,
        summary=summary,
        inconclusive_note=ti("summary_inconclusive") if inconclusive and shown else None,
        rows=rows,
        pins=pins,
        hero_ref=walkaround.hero_frame.frame_ref if walkaround.hero_frame else None,
        clean_line=ti("clean_line", zones=clean) if clean else None,
        unseen_line=ti("unseen_line", zones=unseen) if unseen else None,
        discarded_line=_discarded_line(discarded),
        discarded_count=len(discarded),
        no_pin_note=ti("no_pin_note", numbers=_numbers(no_pin)) if no_pin else None,
        conformity=conformity_block,
        sheet_fingerprint=fingerprint,
        footer=brand.footer_note or ti("footer_auto"),
    )
