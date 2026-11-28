"""Customer-report view-model (L4): ``Inspection`` -> fully localised ``ReportView``.

HTML, PDF and the app preview all render this one model, so customer text lives only here and in ``strings``.
Honesty rules: nothing unmeasured shows a number or "Correcto"; confidence is shown in words; mock data is
announced by a banner; advice (tyre age, uneven wear) is phrased as advice or possibility, never as a diagnosis.
The plate appears only in the header and is never logged.
"""

from __future__ import annotations

import enum
import logging
import zoneinfo
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta, timezone, tzinfo
from pathlib import Path
from typing import TYPE_CHECKING

from pydantic import BaseModel, ConfigDict

from rodi.contracts import (
    Axle,
    AxleAction,
    AxleRecommendation,
    Inspection,
    Origin,
    Status,
    TreadCategory,
    TreadResult,
    TyreCodeResult,
    TyreInspection,
    TyrePosition,
    TyreSpec,
    WearPattern,
)
from rodi.report.recommend import (
    LOW_CONFIDENCE_BELOW,
    AgeAdvice,
    WearAdvice,
    age_advice,
    inspection_has_mock,
    recommend,
    tyre_category,
    wear_advice,
)
from rodi.report.strings import Lang, fmt_mm, parse_lang, t
from rodi.tyre import tables

if TYPE_CHECKING:
    from rodi.api.settings import ApiSettings

logger = logging.getLogger(__name__)

# Confidence bands for the customer wording. A guess owned by C; B may recalibrate after L3 calibration.
CONFIDENCE_MEASURED_FROM = 0.8
CONFIDENCE_ESTIMATED_FROM = LOW_CONFIDENCE_BELOW

_AXLE_POSITIONS: dict[Axle, tuple[TyrePosition, TyrePosition]] = {
    Axle.FRONT: (TyrePosition.FL, TyrePosition.FR),
    Axle.REAR: (TyrePosition.RL, TyrePosition.RR),
}
_REPORT_TZ_NAME = "Europe/Madrid"
_CET = timezone(timedelta(hours=1), "CET")
_CEST = timezone(timedelta(hours=2), "CEST")
_SIDEWALL_UNUSABLE = (Status.UNMEASURABLE, Status.ERROR)
_STANDARD_POSITIONS = (TyrePosition.FL, TyrePosition.FR, TyrePosition.RL, TyrePosition.RR)


class _View(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


class State(enum.StrEnum):
    """Traffic-light state shown to the customer (``unmeasured`` is never shown as ok)."""

    OK = "ok"
    PLAN = "plan"
    CHANGE = "change"
    ILLEGAL = "illegal"
    UNMEASURED = "unmeasured"


_STATE_FROM_CATEGORY = {
    TreadCategory.OK: State.OK,
    TreadCategory.PLAN: State.PLAN,
    TreadCategory.CHANGE: State.CHANGE,
    TreadCategory.ILLEGAL: State.ILLEGAL,
}
_ACTION_STATE = {
    AxleAction.NONE: State.OK,
    AxleAction.PLAN: State.PLAN,
    AxleAction.REPLACE: State.CHANGE,
    AxleAction.REPLACE_NOW: State.ILLEGAL,
}
_ACTION_SENTENCE = {
    AxleAction.NONE: "rec_none",
    AxleAction.PLAN: "rec_plan",
    AxleAction.REPLACE: "rec_replace",
    AxleAction.REPLACE_NOW: "rec_replace_now",
}
_WEAR_KEY = {
    WearPattern.INNER_EDGE: "wear_inner",
    WearPattern.OUTER_EDGE: "wear_outer",
    WearPattern.BOTH_EDGES: "wear_both",
    WearPattern.CENTRE: "wear_centre",
}


@dataclass(frozen=True)
class ReportBranding:
    """Workshop branding. ``logo_path`` is used by the renderers only (never serialised into the view)."""

    workshop_name: str | None = None
    logo_path: Path | None = None
    footer_note: str | None = None

    @classmethod
    def from_settings(cls, settings: ApiSettings) -> ReportBranding:
        return cls(settings.report_workshop_name, settings.report_logo_path, settings.report_footer_note)


class TyreRow(_View):
    position: TyrePosition
    position_label: str
    depth_text: str | None  # "4,8 mm"; None when not measured (never a number then)
    state: State
    state_label: str
    reliability_label: str | None
    needs_verification: bool
    size_text: str  # "205/55 R16 · carga máx. 615 kg · hasta 210 km/h" or "No leído"
    age_text: str
    unmeasured_text: str | None  # set when depth_text is None (or tyre missing)


class AxleBlock(_View):
    axle: Axle
    title: str
    state: State
    state_label: str
    headline: str  # "Eje trasero: Cambiar"
    sentences: list[str]
    positions: list[TyrePosition]
    needs_verification: bool


class ReportView(_View):
    lang: Lang
    title: str
    workshop_name: str
    date_label: str
    date_text: str
    plate_label: str
    plate: str | None
    is_mock: bool
    mock_banner: str | None
    recommendation_title: str
    axles: list[AxleBlock]
    tyres_title: str
    tyre_columns: list[str]
    tyres: list[TyreRow]
    notes: list[str]
    legend_title: str
    legend: list[str]
    footer: str


def _reliability(tyre: TyreInspection, incomplete: bool, lang: Lang) -> tuple[str | None, bool]:
    """(word, needs_verification) for a measured tread; (None, True) when there is no tread at all."""
    tread = tyre.tread
    if tread is None:
        return None, True
    if tread.origin is Origin.MANUAL:
        return t(lang, "rel_manual"), tread.needs_verification or incomplete
    if incomplete or tread.needs_verification or tread.confidence < CONFIDENCE_ESTIMATED_FROM:
        return t(lang, "rel_verify"), True
    if tread.confidence >= CONFIDENCE_MEASURED_FROM:
        return t(lang, "rel_measured"), False
    return t(lang, "rel_estimated"), False


def _last_sunday_utc(year: int, month: int) -> datetime:
    """01:00 UTC on the last Sunday of ``month`` (EU summer-time switch instant)."""
    day = datetime(year, month, 31 if month in (3, 10) else 30, 1, tzinfo=UTC)
    return day - timedelta(days=(day.weekday() + 1) % 7)


def _fallback_madrid_tz(moment_utc: datetime) -> tzinfo:
    """EU rule (last Sunday of March to last Sunday of October, 01:00 UTC): used when tzdata is missing."""
    start, end = _last_sunday_utc(moment_utc.year, 3), _last_sunday_utc(moment_utc.year, 10)
    return _CEST if start <= moment_utc < end else _CET


def local_date_text(moment: datetime) -> str:
    """Date as dd/mm/yyyy in Europe/Madrid (naive datetimes are taken as UTC)."""
    moment_utc = moment.replace(tzinfo=UTC) if moment.tzinfo is None else moment.astimezone(UTC)
    try:
        zone: tzinfo = zoneinfo.ZoneInfo(_REPORT_TZ_NAME)
    except zoneinfo.ZoneInfoNotFoundError:  # Windows without the tzdata package
        zone = _fallback_madrid_tz(moment_utc)
    return moment_utc.astimezone(zone).strftime("%d/%m/%Y")


def _sidewall_usable(sidewall: TyreCodeResult | None) -> bool:
    return sidewall is not None and sidewall.spec is not None and sidewall.status not in _SIDEWALL_UNUSABLE


def _sidewall_doubtful(sidewall: TyreCodeResult | None) -> bool:
    """A usable sidewall read that is low-confidence, flagged for verification or not plainly OK."""
    if sidewall is None or not _sidewall_usable(sidewall):
        return False
    return (
        sidewall.status is not Status.OK
        or sidewall.needs_verification
        or sidewall.confidence < CONFIDENCE_ESTIMATED_FROM
    )


def _size_text(sidewall: TyreCodeResult | None, lang: Lang) -> str:
    """Size in plain words from known fields only; ``No leído`` when nothing usable."""
    spec: TyreSpec | None = sidewall.spec if sidewall is not None else None
    if not _sidewall_usable(sidewall) or spec is None or not spec.normalized:
        return t(lang, "size_unread")
    parts = [spec.normalized]
    load_kg = spec.load_kg
    if load_kg is None and spec.load_index is not None:
        load_kg = tables.load_kg(spec.load_index)
    if load_kg is not None:
        parts.append(t(lang, "size_load", kg=load_kg))
    speed_kmh = spec.speed_kmh
    if speed_kmh is None and spec.speed_symbol is not None:
        speed_kmh = tables.speed_kmh(spec.speed_symbol)
    if speed_kmh is not None:
        key = "size_speed_over" if spec.speed_is_minimum else "size_speed"
        parts.append(t(lang, key, kmh=speed_kmh))
    text = " · ".join(parts)
    return f"{text} {t(lang, 'verify_suffix')}" if _sidewall_doubtful(sidewall) else text


def _age_text(tyre: TyreInspection, lang: Lang) -> str:
    if age_advice(tyre) is AgeAdvice.UNKNOWN or tyre.sidewall is None or tyre.sidewall.spec is None:
        return t(lang, "age_na")
    suffix = f" {t(lang, 'verify_suffix')}" if _sidewall_doubtful(tyre.sidewall) else ""
    dot = tyre.sidewall.spec.dot
    age = dot.age_years if dot is not None else None
    if age is None:
        return t(lang, "age_na")
    # whole years, rounded down: never overstates the age
    return t(lang, "age_years", n=int(age)) + suffix


def _position_label(position: TyrePosition, lang: Lang) -> str:
    key = f"pos_{position.value}"
    try:
        return t(lang, key)
    except KeyError:
        return position.value


def _tyre_row(position: TyrePosition, tyre: TyreInspection | None, lang: Lang) -> TyreRow:
    label = _position_label(position, lang)
    if tyre is None:
        return TyreRow(
            position=position,
            position_label=label,
            depth_text=None,
            state=State.UNMEASURED,
            state_label=t(lang, "cat_unmeasured"),
            reliability_label=None,
            needs_verification=True,
            size_text=t(lang, "size_unread"),
            age_text=t(lang, "age_na"),
            unmeasured_text=t(lang, "missing_tyre"),
        )
    tread: TreadResult | None = tyre.tread
    category, incomplete = tyre_category(tread)
    reliability, verify = _reliability(tyre, incomplete, lang)
    measured = tread is not None and category is not None
    min_mm = tread.min_mm if tread is not None else None
    state = _STATE_FROM_CATEGORY[category] if category is not None else State.UNMEASURED
    return TyreRow(
        position=position,
        position_label=label,
        depth_text=fmt_mm(min_mm) if measured and min_mm is not None else None,
        state=state,
        state_label=t(lang, f"cat_{state.value}"),
        reliability_label=reliability if measured else None,
        needs_verification=verify or not measured,
        size_text=_size_text(tyre.sidewall, lang),
        age_text=_age_text(tyre, lang),
        unmeasured_text=None if measured else t(lang, "unmeasurable"),
    )


def _axle_block(rec: AxleRecommendation, rows: dict[TyrePosition, TyreRow], lang: Lang) -> AxleBlock:
    pair = _AXLE_POSITIONS[rec.axle]
    unmeasured = [p for p in pair if rows[p].state is State.UNMEASURED]
    no_data = len(unmeasured) == len(pair)
    partial = bool(unmeasured) and not no_data
    # a measured tyre with an actual action keeps it; "no action" next to an unmeasured tyre is never "ok"
    unknown = no_data or (partial and rec.action is AxleAction.NONE)
    state = State.UNMEASURED if unknown else _ACTION_STATE[rec.action]
    title = t(lang, f"axle_{rec.axle.value}")
    state_label = t(lang, f"cat_{state.value}")
    if no_data:
        sentences = [t(lang, "unmeasurable")]
    else:
        sentences = [t(lang, "rec_none")] if rec.action is AxleAction.NONE and not unmeasured else []
        if rec.action is not AxleAction.NONE:
            doubtful_read = any(rows[p].needs_verification for p in pair if p not in unmeasured)
            hedge = rec.action is AxleAction.REPLACE_NOW and doubtful_read
            sentences.append(t(lang, "rec_replace_now_verify" if hedge else _ACTION_SENTENCE[rec.action]))
            sentences.append(t(lang, "rec_pair_note"))
        for position in unmeasured:
            label = rows[position].position_label.lower()
            sentences.append(t(lang, "rec_missing_tyre", pos=label))
    verify = rec.needs_verification or unknown
    if verify:
        sentences.append(t(lang, "rec_verify"))
    return AxleBlock(
        axle=rec.axle,
        title=title,
        state=state,
        state_label=state_label,
        headline=f"{title}: {state_label}",
        sentences=sentences,
        positions=[] if unknown else list(rec.positions),
        needs_verification=verify,
    )


def _notes(tyres: list[TyreInspection], lang: Lang) -> list[str]:
    notes: list[str] = []
    for tyre in sorted(tyres, key=lambda x: x.position.value):
        who = _position_label(tyre.position, lang)
        if wear_advice(tyre.tread) is not WearAdvice.NONE and tyre.tread is not None:
            notes.append(f"{who}: {t(lang, _WEAR_KEY[tyre.tread.wear])}")
        if age_advice(tyre) is AgeAdvice.OLD:
            key = "age_old_verify" if _sidewall_doubtful(tyre.sidewall) else "age_old"
            notes.append(f"{who}: {t(lang, key)}")
    return notes


def build_report_view(
    inspection: Inspection, lang: str | Lang = Lang.ES, branding: ReportBranding | None = None
) -> ReportView:
    """Build the localised view; recommendations are computed here (the stored ones are ignored)."""
    lg = parse_lang(lang)
    brand = branding or ReportBranding()
    by_position = {x.position: x for x in inspection.tyres}
    positions = list(_STANDARD_POSITIONS)
    if TyrePosition.SPARE in by_position:
        positions.append(TyrePosition.SPARE)
    rows = {p: _tyre_row(p, by_position.get(p), lg) for p in positions}
    mock = inspection_has_mock(inspection)
    axles = [_axle_block(r, rows, lg) for r in recommend(inspection)]
    logger.debug("report view built: lang=%s mock=%s tyres=%d", lg.value, mock, len(inspection.tyres))
    return ReportView(
        lang=lg,
        title=t(lg, "title"),
        workshop_name=brand.workshop_name or t(lg, "default_workshop"),
        date_label=t(lg, "date"),
        date_text=local_date_text(inspection.created_at),
        plate_label=t(lg, "plate"),
        plate=inspection.vehicle.plate or None,
        is_mock=mock,
        mock_banner=t(lg, "mock_banner") if mock else None,
        recommendation_title=t(lg, "rec_title"),
        axles=axles,
        tyres_title=t(lg, "col_tyre"),
        tyre_columns=[
            t(lg, k) for k in ("col_tyre", "col_depth", "col_state", "col_reliability", "col_size", "col_age")
        ],
        tyres=list(rows.values()),
        notes=_notes(inspection.tyres, lg),
        legend_title=t(lg, "legend_title"),
        legend=[
            t(lg, k) for k in ("legend_ok", "legend_plan", "legend_change", "legend_illegal", "legend_conf")
        ],
        footer=brand.footer_note or t(lg, "footer_default"),
    )
