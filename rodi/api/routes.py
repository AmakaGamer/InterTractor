"""HTTP routes for inspections, tyre/walk-around uploads and job polling (slot C).

Handlers stay thin: validate -> store upload -> register a job -> run the domain function in the background.
Nothing here logs vehicle data, client filenames or request bodies.
"""

from __future__ import annotations

import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, Literal, Self

from fastapi import APIRouter, BackgroundTasks, File, Form, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field, model_validator

from rodi.api.errors import ApiProblem
from rodi.api.jobs import STORE_FAILED, JobRegistry, JobResult, fail_job, run_job
from rodi.api.manual import (
    MAX_TYRE_TEXT_CHARS,
    ManualSidewallRequest,
    ManualTreadRequest,
    build_manual_sidewall,
    build_manual_tread,
    is_mock_result,
)
from rodi.api.settings import ApiSettings
from rodi.api.store import (
    L1_OWNER_PREFIX,
    WALKAROUND_SLOT,
    HistoryAction,
    InspectionStore,
    StoredInspection,
    TyrePart,
    claim_slot,
    review_damage,
    set_tyre_part,
    set_walkaround,
    tyre_slot,
)
from rodi.api.uploads import MAX_IMAGES_PER_REQUEST, save_uploads
from rodi.contracts import (
    DamageItem,
    Inspection,
    InspectionKind,
    Job,
    JobKind,
    ReviewDecision,
    Status,
    TreadResult,
    TreadZone,
    TyreCodeResult,
    TyrePosition,
    Vehicle,
    WalkaroundDiff,
    WalkaroundResult,
    updated,
)
from rodi.damage.diff import compare_walkarounds
from rodi.scoring import zone_key
from rodi.services import Services

logger = logging.getLogger(__name__)

# Multipart parts per request: the app sends at most MAX_IMAGES_PER_REQUEST files and no extra fields. The headroom
# keeps the friendly "too many files" error in save_uploads while stopping part floods before they are spooled.
MAX_MULTIPART_PARTS = 10
router = APIRouter(form_limits={"max_files": MAX_MULTIPART_PARTS, "max_fields": MAX_MULTIPART_PARTS})

MAX_NOTES_CHARS = 500  # free-text note on the intake sheet; guess, keeps the stored file small
_MIB = 1024 * 1024
_SIDEWALL_LEVEL: Literal[2] = 2
_API_METHOD = "api"
_USABLE = (Status.OK, Status.LOW_CONFIDENCE)  # results that carry a value
_ACCEPTED_POSITIONS = frozenset({TyrePosition.FL, TyrePosition.FR, TyrePosition.RL, TyrePosition.RR})


class CreateInspectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    vehicle: Vehicle | None = None
    kind: InspectionKind = InspectionKind.CHECK_IN
    notes: str | None = Field(default=None, max_length=MAX_NOTES_CHARS)


class TyreCodeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(min_length=1, max_length=MAX_TYRE_TEXT_CHARS)
    inspection_id: str | None = None
    position: TyrePosition | None = None

    @model_validator(mode="after")
    def _attach_both_or_neither(self) -> Self:
        if (self.inspection_id is None) != (self.position is None):
            raise ValueError("inspection_id and position must be given together")
        return self


class DamageReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    review: ReviewDecision
    review_note: str | None = Field(default=None, max_length=MAX_NOTES_CHARS)


def _store(request: Request) -> InspectionStore:
    store: InspectionStore = request.app.state.store
    return store


def _registry(request: Request) -> JobRegistry:
    registry: JobRegistry = request.app.state.registry
    return registry


def _settings(request: Request) -> ApiSettings:
    settings: ApiSettings = request.app.state.settings
    return settings


def _services(request: Request) -> Services:
    services: Services = request.app.state.services
    return services


def _parse_position(raw: str) -> TyrePosition:
    for position in _ACCEPTED_POSITIONS:
        if position.value == raw:
            return position
    raise ApiProblem(422, "invalid_position", "Position must be one of FL, FR, RL, RR")


def _now() -> datetime:
    return datetime.now(UTC)


def _discard(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


def _queue_job(
    request: Request,
    background: BackgroundTasks,
    *,
    kind: JobKind,
    inspection_id: str,
    slot: str,
    paths: list[Path],
    work: Callable[[], JobResult],
    fallback: Callable[[str], JobResult],
    apply: Callable[[StoredInspection, JobResult, str], StoredInspection],
) -> Job:
    """Create the job, claim the slot, and schedule the runner. Removes the uploads if bookkeeping fails."""
    registry, store = _registry(request), _store(request)
    try:
        job = registry.create(kind, inspection_id)
    except ApiProblem:
        _discard(paths)
        raise
    try:
        store.update(inspection_id, lambda stored: claim_slot(stored, slot, job.job_id))
    except Exception:
        fail_job(registry, job.job_id, STORE_FAILED, "Could not store the result")
        _discard(paths)
        raise

    def on_result(result: JobResult) -> bool:
        """Store ``result``; False if it was ignored (late job, or an error that must not erase a good value)."""
        applied = False

        def write(stored: StoredInspection) -> StoredInspection:
            nonlocal applied
            new = apply(stored, result, job.job_id)
            applied = new is not stored
            return new

        store.update(inspection_id, write)
        return applied

    semaphore: threading.Semaphore = request.app.state.semaphore
    background.add_task(
        run_job, registry, job.job_id, work=work, fallback=fallback, on_result=on_result, semaphore=semaphore
    )
    return job


def _apply_tyre(
    position: TyrePosition, part: TyrePart
) -> Callable[[StoredInspection, JobResult, str], StoredInspection]:
    def apply(stored: StoredInspection, result: JobResult, job_id: str) -> StoredInspection:
        if not isinstance(result, TyreCodeResult | TreadResult):
            raise TypeError("unexpected result type for a tyre slot")
        if _would_erase_good_value(_current_tyre_part(stored, position, part), result):
            return stored
        return set_tyre_part(stored, position, part, result, job_id=job_id, action=HistoryAction.JOB_RESULT)

    return apply


def _apply_walkaround(stored: StoredInspection, result: JobResult, job_id: str) -> StoredInspection:
    if not isinstance(result, WalkaroundResult):
        raise TypeError("unexpected result type for the walk-around slot")
    if _would_erase_good_value(stored.inspection.walkaround, result):
        return stored
    return set_walkaround(stored, result, job_id=job_id, action=HistoryAction.JOB_RESULT)


def _current_tyre_part(
    stored: StoredInspection, position: TyrePosition, part: TyrePart
) -> TyreCodeResult | TreadResult | None:
    tyre = next((t for t in stored.inspection.tyres if t.position == position), None)
    if tyre is None:
        return None
    return tyre.sidewall if part == "sidewall" else tyre.tread


def _would_erase_good_value(current: JobResult | None, incoming: JobResult) -> bool:
    """A processing error (retake that crashed) must not replace an existing ok/low_confidence value."""
    return incoming.status is Status.ERROR and current is not None and current.status in _USABLE


@router.post("/inspections", status_code=201, response_model=Inspection)
async def create_inspection(request: Request, body: CreateInspectionRequest | None = None) -> Inspection:
    body = body or CreateInspectionRequest()
    return _store(request).create(body.vehicle, body.kind, body.notes)


@router.get("/inspections/{inspection_id}", response_model=Inspection)
async def get_inspection(request: Request, inspection_id: str) -> Inspection:
    return _store(request).get(inspection_id).inspection


def _tread_zones(zone_tags: list[str] | None) -> list[TreadZone | None] | None:
    """D-044: the optional ``zones`` form field, one per file -> zones; an unknown value is None, never a 422.

    None when no value names a zone, so measurers without the argument keep working. A list whose length differs
    from the files is passed on as is: L3 ignores it and flags the result.
    """
    if not zone_tags:
        return None
    zones = [TreadZone(z) if (z := zone_key(tag)) else None for tag in zone_tags]
    return zones if any(z is not None for z in zones) else None


async def _tyre_upload(
    request: Request,
    background: BackgroundTasks,
    inspection_id: str,
    position_raw: str,
    files: list[UploadFile],
    part: TyrePart,
    zone_tags: list[str] | None = None,
) -> Job:
    _store(request).get(inspection_id)  # 404 before anything touches the disk
    position = _parse_position(position_raw)
    settings, services = _settings(request), _services(request)
    paths = await save_uploads(
        files,
        allowed="image",
        dest_dir=settings.upload_dir / inspection_id,
        max_bytes=settings.max_image_mb * _MIB,
        max_count=MAX_IMAGES_PER_REQUEST,
    )
    element_id = f"{inspection_id}_{position.value}"
    work: Callable[[], JobResult]
    fallback: Callable[[str], JobResult]
    if part == "sidewall":
        kind = JobKind.SIDEWALL

        def work() -> JobResult:
            return services.read_sidewall(paths, element_id=element_id, position=position)

        def fallback(reason: str) -> JobResult:
            return TyreCodeResult.failed(
                level=_SIDEWALL_LEVEL,
                element_id=element_id,
                status=Status.ERROR,
                reason=reason,
                method=_API_METHOD,
            )
    else:
        kind = JobKind.TREAD

        zones = _tread_zones(zone_tags)

        def work() -> JobResult:
            if zones is None:
                return services.measure_tread(paths, element_id=element_id, position=position)
            return services.measure_tread(paths, element_id=element_id, position=position, zones=zones)

        def fallback(reason: str) -> JobResult:
            return TreadResult.failed(
                element_id=element_id,
                status=Status.ERROR,
                reason=reason,
                method=_API_METHOD,
                position=position,
            )

    return _queue_job(
        request,
        background,
        kind=kind,
        inspection_id=inspection_id,
        slot=tyre_slot(position, part),
        paths=paths,
        work=work,
        fallback=fallback,
        apply=_apply_tyre(position, part),
    )


@router.post("/inspections/{inspection_id}/tyres/{position}/sidewall", status_code=202, response_model=Job)
async def upload_sidewall(
    request: Request,
    background: BackgroundTasks,
    inspection_id: str,
    position: str,
    files: Annotated[list[UploadFile] | None, File()] = None,
) -> Job:
    return await _tyre_upload(request, background, inspection_id, position, files or [], "sidewall")


@router.post("/inspections/{inspection_id}/tyres/{position}/tread", status_code=202, response_model=Job)
async def upload_tread(
    request: Request,
    background: BackgroundTasks,
    inspection_id: str,
    position: str,
    files: Annotated[list[UploadFile] | None, File()] = None,
    zones: Annotated[list[str] | None, Form()] = None,
) -> Job:
    """1-3 tread photos; optional ``zones`` (repeated, same order as ``files``): inner | centre | outer (D-044)."""
    return await _tyre_upload(
        request, background, inspection_id, position, files or [], "tread", zone_tags=zones
    )


@router.post("/inspections/{inspection_id}/walkaround", status_code=202, response_model=Job)
async def upload_walkaround(
    request: Request,
    background: BackgroundTasks,
    inspection_id: str,
    file: Annotated[UploadFile | None, File()] = None,
) -> Job:
    inspection = _store(request).get(inspection_id).inspection
    settings, services = _settings(request), _services(request)
    paths = await save_uploads(
        [file] if file is not None else [],
        allowed="video",
        dest_dir=settings.upload_dir / inspection_id,
        max_bytes=settings.max_video_mb * _MIB,
        max_count=1,
    )
    element_id = f"{inspection_id}_walkaround"
    kind = inspection.kind

    def work() -> JobResult:
        return services.analyse_walkaround(paths[0], element_id=element_id, kind=kind)

    def fallback(reason: str) -> JobResult:
        return WalkaroundResult.failed(
            element_id=element_id, status=Status.ERROR, reason=reason, method=_API_METHOD, kind=kind
        )

    return _queue_job(
        request,
        background,
        kind=JobKind.WALKAROUND,
        inspection_id=inspection_id,
        slot=WALKAROUND_SLOT,
        paths=paths,
        work=work,
        fallback=fallback,
        apply=_apply_walkaround,
    )


@router.get("/inspections/{inspection_id}/diff/{checkin_id}", response_model=WalkaroundDiff)
async def walkaround_diff(request: Request, inspection_id: str, checkin_id: str) -> WalkaroundDiff:
    """L5 extra: this inspection's walk-around (check-out) against an earlier one (check-in), D-021 rules."""
    store = _store(request)
    check_out = store.get(inspection_id).inspection.walkaround
    check_in = store.get(checkin_id).inspection.walkaround
    if inspection_id == checkin_id:
        raise ApiProblem(422, "same_inspection", "Choose a different inspection to compare with")
    if check_in is None or check_out is None:
        raise ApiProblem(409, "no_walkaround", "Both inspections need a walk-around video result")
    return compare_walkarounds(check_in, check_out)


@router.get("/jobs/{job_id}", response_model=Job)
async def get_job(request: Request, job_id: str) -> Job:
    job = _registry(request).get(job_id)
    if job is None:
        raise ApiProblem(404, "not_found", "Unknown job")
    return job


def _store_manual(
    request: Request,
    inspection_id: str,
    position: TyrePosition,
    part: TyrePart,
    value: TreadResult | TyreCodeResult,
) -> Inspection:
    stored = _store(request).update(
        inspection_id,
        lambda s: set_tyre_part(s, position, part, value, job_id=None, action=HistoryAction.MANUAL_EDIT),
    )
    return stored.inspection


@router.put("/inspections/{inspection_id}/tyres/{position}/sidewall", response_model=Inspection)
def put_sidewall(
    request: Request, inspection_id: str, position: str, body: ManualSidewallRequest
) -> Inspection:
    _store(request).get(inspection_id)  # 404 before parsing
    pos = _parse_position(position)
    element_id = f"{inspection_id}_{pos.value}"
    try:
        parsed = _services(request).parse_tyre_code(body.text, element_id=element_id)
    except Exception as exc:
        logger.error("manual sidewall parse failed exc_type=%s", type(exc).__name__)
        raise ApiProblem(422, "unparsable_code", "Could not parse the tyre code") from None
    if is_mock_result(parsed):
        raise ApiProblem(422, "mock_not_allowed", "Mock data cannot be saved as a manual value")
    if parsed.status not in _USABLE or parsed.spec is None:
        raise ApiProblem(422, "unparsable_code", "Could not parse the tyre code")
    value = build_manual_sidewall(parsed, text=body.text, element_id=element_id, position=pos, now=_now())
    return _store_manual(request, inspection_id, pos, "sidewall", value)


@router.put("/inspections/{inspection_id}/tyres/{position}/tread", response_model=Inspection)
def put_tread(request: Request, inspection_id: str, position: str, body: ManualTreadRequest) -> Inspection:
    _store(request).get(inspection_id)
    pos = _parse_position(position)
    value = build_manual_tread(
        body,
        element_id=f"{inspection_id}_{pos.value}",
        position=pos,
        uncertainty_mm=_settings(request).manual_tread_uncertainty_mm,
        now=_now(),
    )
    return _store_manual(request, inspection_id, pos, "tread", value)


def _attach_text_result(
    store: InspectionStore, inspection_id: str, position: TyrePosition, result: TyreCodeResult
) -> TyreCodeResult:
    """Store a usable L1 result in the sidewall slot as the parser produced it (origin/method untouched, so
    mock stays mock). Owner ``l1:<uuid>``: the newest writer wins. Returns the value as stored."""
    slot = tyre_slot(position, "sidewall")
    owner = f"{L1_OWNER_PREFIX}{uuid.uuid4().hex}"
    value = updated(result, position=position)

    def apply(stored: StoredInspection) -> StoredInspection:
        claimed = claim_slot(stored, slot, owner)
        return set_tyre_part(
            claimed, position, "sidewall", value, job_id=owner, action=HistoryAction.JOB_RESULT
        )

    stored = store.update(inspection_id, apply)
    tyre = next((t for t in stored.inspection.tyres if t.position == position), None)
    return tyre.sidewall if tyre is not None and tyre.sidewall is not None else value


@router.post("/tyre-codes", response_model=TyreCodeResult)
def post_tyre_code(request: Request, body: TyreCodeRequest) -> TyreCodeResult:
    store = _store(request)
    position = _parse_position(body.position.value) if body.position is not None else None
    if body.inspection_id is not None:
        store.get(body.inspection_id)
    element_id = f"{body.inspection_id}_{position.value}" if body.inspection_id and position else "tyre-text"
    try:
        result = _services(request).parse_tyre_code(body.text, element_id=element_id)
    except Exception as exc:
        logger.error("L1 text parsing failed exc_type=%s", type(exc).__name__)
        return TyreCodeResult.failed(
            level=1,
            element_id=element_id,
            status=Status.ERROR,
            reason="Could not parse the tyre code",
            method=_API_METHOD,
        )
    if body.inspection_id is None or position is None or result.status not in _USABLE:
        return result
    return _attach_text_result(store, body.inspection_id, position, result)


@router.patch("/inspections/{inspection_id}/damages/{damage_id}", response_model=DamageItem)
def patch_damage(
    request: Request, inspection_id: str, damage_id: str, body: DamageReviewRequest
) -> DamageItem:
    stored = _store(request).update(
        inspection_id, lambda s: review_damage(s, damage_id, body.review, body.review_note)
    )
    walk = stored.inspection.walkaround
    item = next((d for d in walk.damages if d.damage_id == damage_id), None) if walk else None
    if item is None:
        raise ApiProblem(404, "not_found", "Unknown damage")
    return item
