"""L5 intake-sheet routes, part 1: customer conformity (ticks + names + signature) and evidence artifacts.

Handlers are sync ``def`` (threadpool). The signature PNG, names and observations are personal data: they are never
logged. The signature PNG is never returned by a JSON route; the names and observations ARE returned by
GET/PUT/DELETE ``conformity`` and ``intake.json`` (LAN-only demo, no authentication). Artifact access is scoped to the refs the
inspection's own walk-around references, and every failure is the same 404 (no existence oracle).
"""

from __future__ import annotations

import base64
import logging
import traceback
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated, TypeVar

from fastapi import APIRouter, File, Form, Request, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel

from rodi.api.conformity import MAX_SIGNATURE_BYTES, check_text_fields, clean_signature_png
from rodi.api.errors import ApiProblem
from rodi.api.settings import ApiSettings
from rodi.api.store import (
    ConformityRecord,
    InspectionNotFound,
    InspectionStore,
    StoredInspection,
    clear_conformity,
    set_conformity,
)
from rodi.contracts import Status, WalkaroundResult
from rodi.errors import RodiError
from rodi.report.artifacts import allowed_refs, make_image_source, resolve_artifact
from rodi.report.intake_pdf import render_intake_pdf
from rodi.report.intake_viewmodel import (
    ConformityInfo,
    IntakeView,
    RowStatus,
    build_intake_view,
    effective_status,
)
from rodi.report.intake_viewmodel import sheet_fingerprint as fingerprint_of
from rodi.report.viewmodel import ReportBranding

logger = logging.getLogger(__name__)

router = APIRouter()

_NO_STORE = {"Cache-Control": "no-store"}
_ARTIFACT_HEADERS = {**_NO_STORE, "X-Content-Type-Options": "nosniff"}
_READ_CHUNK_BYTES = 64 * 1024
FILENAME_ID_CHARS = 8  # leading chars of the inspection id in the PDF filename (never the plate)
T = TypeVar("T")


class ConformityState(BaseModel):
    """Metadata of the stored conformity. Never carries the signature image."""

    signed: bool
    valid: bool  # False when the sheet changed after signing (stale) or there is nothing to sign
    signed_at_text: str | None
    customer_name: str | None
    receptionist_name: str | None
    observations: str | None
    needs_pending_tick: bool
    accepted_pending: bool


def _store(request: Request) -> InspectionStore:
    store: InspectionStore = request.app.state.store
    return store


def _walkaround(stored: StoredInspection) -> WalkaroundResult | None:
    return stored.inspection.walkaround


def _needs_pending_tick(walkaround: WalkaroundResult) -> bool:
    return any(effective_status(d) is RowStatus.PENDING for d in walkaround.damages)


def _usable_walkaround(stored: StoredInspection) -> WalkaroundResult:
    walkaround = _walkaround(stored)
    if walkaround is None:
        raise ApiProblem(409, "no_walkaround", "The inspection has no walk-around yet")
    if walkaround.status in (Status.UNMEASURABLE, Status.ERROR):
        raise ApiProblem(409, "walkaround_unusable", "The walk-around could not be completed")
    return walkaround


def _signed_at_text(request: Request, stored: StoredInspection, record: ConformityRecord) -> str | None:
    """Local date/time of a valid signature (from the sheet view, so it matches the PDF); None otherwise."""
    settings: ApiSettings = request.app.state.settings
    info = ConformityInfo(signed_at=record.signed_at, sheet_fingerprint=record.sheet_fingerprint)
    try:
        view = build_intake_view(stored.inspection, info, ReportBranding.from_settings(settings))
    except RodiError:
        return None
    return view.conformity.signed_at_text


def _state(request: Request, stored: StoredInspection) -> ConformityState:
    walkaround = _walkaround(stored)
    needs_tick = walkaround is not None and _needs_pending_tick(walkaround)
    record = stored.conformity
    if record is None:
        return ConformityState(
            signed=False,
            valid=False,
            signed_at_text=None,
            customer_name=None,
            receptionist_name=None,
            observations=None,
            needs_pending_tick=needs_tick,
            accepted_pending=False,
        )
    valid = walkaround is not None and record.sheet_fingerprint == fingerprint_of(walkaround)
    return ConformityState(
        signed=True,
        valid=valid,
        signed_at_text=_signed_at_text(request, stored, record) if valid else None,
        customer_name=record.customer_name,
        receptionist_name=record.receptionist_name,
        observations=record.observations,
        needs_pending_tick=needs_tick,
        accepted_pending=record.accepted_pending and valid,
    )


def _read_signature(upload: UploadFile) -> bytes:
    """Read at most the cap plus one byte: oversize is rejected without buffering the rest."""
    data = bytearray()
    while len(data) <= MAX_SIGNATURE_BYTES:
        chunk = upload.file.read(min(_READ_CHUNK_BYTES, MAX_SIGNATURE_BYTES + 1 - len(data)))
        if not chunk:
            break
        data.extend(chunk)
    if len(data) > MAX_SIGNATURE_BYTES:
        raise ApiProblem(413, "too_large", "The signature image is too large")
    return bytes(data)


@router.put("/inspections/{inspection_id}/conformity", response_model=ConformityState)
def put_conformity(
    request: Request,
    inspection_id: str,
    signature: Annotated[UploadFile, File()],
    accepted: Annotated[bool, Form()],
    sheet_fingerprint: Annotated[str, Form()],
    accepted_pending: Annotated[bool, Form()] = False,
    customer_name: Annotated[str | None, Form()] = None,
    receptionist_name: Annotated[str | None, Form()] = None,
    observations: Annotated[str | None, Form()] = None,
) -> Response:
    store = _store(request)
    _usable_walkaround(store.get(inspection_id))  # 404 / 409 before any upload work
    texts = check_text_fields(
        {"customer_name": customer_name, "receptionist_name": receptionist_name, "observations": observations}
    )
    if not accepted:
        raise ApiProblem(422, "not_accepted", "The customer must accept the sheet")
    png = clean_signature_png(_read_signature(signature))
    encoded = base64.b64encode(png).decode("ascii")

    def apply(stored: StoredInspection) -> StoredInspection:
        walkaround = _usable_walkaround(stored)  # re-checked under the store lock
        current = fingerprint_of(walkaround)
        if sheet_fingerprint != current:  # the customer signed a sheet that has since changed
            raise ApiProblem(409, "sheet_changed", "The sheet changed; show it to the customer again")
        if _needs_pending_tick(walkaround) and not accepted_pending:
            raise ApiProblem(422, "pending_not_accepted", "The pending points must be acknowledged")
        record = ConformityRecord(
            signature_png_b64=encoded,
            signed_at=datetime.now(UTC),
            sheet_fingerprint=current,
            accepted_pending=accepted_pending,
            customer_name=texts["customer_name"],
            receptionist_name=texts["receptionist_name"],
            observations=texts["observations"],
        )
        return set_conformity(stored, record)

    stored = store.update(inspection_id, apply)
    return Response(
        content=_state(request, stored).model_dump_json(), media_type="application/json", headers=_NO_STORE
    )


@router.get("/inspections/{inspection_id}/conformity", response_model=ConformityState)
def get_conformity(request: Request, inspection_id: str) -> Response:
    stored = _store(request).get(inspection_id)
    return Response(
        content=_state(request, stored).model_dump_json(), media_type="application/json", headers=_NO_STORE
    )


@router.delete("/inspections/{inspection_id}/conformity", response_model=ConformityState)
def delete_conformity(request: Request, inspection_id: str) -> Response:
    stored = _store(request).update(inspection_id, clear_conformity)
    return Response(
        content=_state(request, stored).model_dump_json(), media_type="application/json", headers=_NO_STORE
    )


def _artifact_not_found() -> ApiProblem:
    return ApiProblem(404, "not_found", "Not found")


@router.get("/inspections/{inspection_id}/artifacts/{ref:path}")
def get_artifact(request: Request, inspection_id: str, ref: str) -> Response:
    try:
        stored = _store(request).get(inspection_id)
    except InspectionNotFound:
        raise _artifact_not_found() from None
    walkaround = _walkaround(stored)
    root: Path | None = request.app.state.artifacts_dir
    if walkaround is None or root is None:
        raise _artifact_not_found()
    path = resolve_artifact(root, ref, allowed_refs(walkaround))
    if path is None:
        raise _artifact_not_found()
    try:
        body = path.read_bytes()
    except OSError:
        raise _artifact_not_found() from None
    return Response(content=body, media_type="image/jpeg", headers=_ARTIFACT_HEADERS)


def _guarded(work: Callable[[], T]) -> T:
    """Run rendering; any failure becomes a generic 500 ``report_failed`` (no exception text, no data logged)."""
    try:
        return work()
    except Exception as exc:
        # Frames only: the exception message may embed vehicle data (plate) or names, so it is never logged.
        frames = "".join(traceback.format_tb(exc.__traceback__))
        logger.error("intake rendering failed exc_type=%s frames:\n%s", type(exc).__name__, frames)
        raise ApiProblem(500, "report_failed", "Could not generate the report") from None


def _conformity_info(record: ConformityRecord | None) -> ConformityInfo | None:
    if record is None:
        return None
    return ConformityInfo(
        signed_at=record.signed_at,
        sheet_fingerprint=record.sheet_fingerprint,
        customer_name=record.customer_name,
        receptionist_name=record.receptionist_name,
        observations=record.observations,
        accepted_pending=record.accepted_pending,
    )


def _intake_view(
    request: Request, stored: StoredInspection
) -> tuple[IntakeView, WalkaroundResult, ReportBranding]:
    walkaround = _usable_walkaround(stored)  # 409 before any rendering
    settings: ApiSettings = request.app.state.settings
    branding = ReportBranding.from_settings(settings)
    view = _guarded(
        lambda: build_intake_view(stored.inspection, _conformity_info(stored.conformity), branding)
    )
    return view, walkaround, branding


@router.get("/inspections/{inspection_id}/intake.json", response_model=IntakeView)
def get_intake_json(request: Request, inspection_id: str) -> Response:
    view, _, _ = _intake_view(request, _store(request).get(inspection_id))
    return Response(content=view.model_dump_json(), media_type="application/json", headers=_NO_STORE)


def _valid_signature(stored: StoredInspection, walkaround: WalkaroundResult) -> bytes | None:
    """Signature bytes only while the record still matches the current sheet (otherwise it is stale)."""
    record = stored.conformity
    if record is None or record.sheet_fingerprint != fingerprint_of(walkaround):
        return None
    return base64.b64decode(record.signature_png_b64)


@router.get("/inspections/{inspection_id}/intake.pdf")
def get_intake_pdf(request: Request, inspection_id: str) -> Response:
    stored = _store(request).get(inspection_id)
    view, walkaround, branding = _intake_view(request, stored)
    root: Path | None = request.app.state.artifacts_dir
    signature = _valid_signature(stored, walkaround)

    def render() -> bytes:
        refs = allowed_refs(walkaround)
        images = make_image_source(root, refs) if root is not None else (lambda _ref: None)
        return render_intake_pdf(view, branding, images, signature)

    body = _guarded(render)
    name = f"hoja-recepcion-{inspection_id[:FILENAME_ID_CHARS]}.pdf"
    headers = {**_NO_STORE, "Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content=body, media_type="application/pdf", headers=headers)
