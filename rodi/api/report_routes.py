"""Customer report routes (L4): HTML, PDF and JSON views of one inspection.

Rendering is CPU work, so the handlers are sync ``def`` (run in the threadpool). Recommendations are computed on the
fly by ``rodi.report``; nothing is written to the store. Nothing here logs vehicle data (plate included).
"""

from __future__ import annotations

import logging
import traceback
from collections.abc import Callable
from typing import Annotated, TypeVar

from fastapi import APIRouter, Query, Request
from fastapi.responses import Response

from rodi.api.errors import ApiProblem
from rodi.api.settings import ApiSettings
from rodi.api.store import InspectionStore
from rodi.contracts import Inspection
from rodi.report.html import render_html
from rodi.report.pdf import render_pdf
from rodi.report.strings import Lang, UnsupportedLanguageError, parse_lang
from rodi.report.viewmodel import ReportBranding, ReportView, build_report_view

logger = logging.getLogger(__name__)

router = APIRouter()

FILENAME_ID_CHARS = 8  # leading chars of the inspection id in the PDF filename (never the plate)
# The HTML report is self-contained: inline CSS and data: images only (logo), no scripts, no network.
HTML_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:"
_NO_STORE = {"Cache-Control": "no-store"}
_MAX_LANG_CHARS = 16  # bounds the validated query value

LangQuery = Annotated[str, Query(max_length=_MAX_LANG_CHARS)]
T = TypeVar("T")


def _lang(raw: str) -> Lang:
    try:
        return parse_lang(raw)
    except UnsupportedLanguageError:
        raise ApiProblem(422, "unsupported_language", "Language must be 'es' or 'ca'") from None


def _load(request: Request, inspection_id: str, raw_lang: str) -> tuple[Inspection, Lang, ReportBranding]:
    """Validate the language, then fetch the inspection (unknown id -> the store's 404)."""
    lang = _lang(raw_lang)
    store: InspectionStore = request.app.state.store
    settings: ApiSettings = request.app.state.settings
    inspection = store.get(inspection_id).inspection
    return inspection, lang, ReportBranding.from_settings(settings)


def _guarded(work: Callable[[], T]) -> T:
    """Run rendering; any failure becomes a generic 500 ``report_failed`` (no exception text, no data logged)."""
    try:
        return work()
    except Exception as exc:
        # Frames only: the exception message may embed vehicle data (plate), so it is never logged.
        frames = "".join(traceback.format_tb(exc.__traceback__))
        logger.error("report rendering failed exc_type=%s frames:\n%s", type(exc).__name__, frames)
        raise ApiProblem(500, "report_failed", "Could not generate the report") from None


@router.get("/inspections/{inspection_id}/report")
def get_report_html(request: Request, inspection_id: str, lang: LangQuery = "es") -> Response:
    inspection, lg, branding = _load(request, inspection_id, lang)
    body = _guarded(lambda: render_html(build_report_view(inspection, lg, branding), branding))
    headers = {**_NO_STORE, "Content-Security-Policy": HTML_CSP}
    return Response(content=body, media_type="text/html; charset=utf-8", headers=headers)


@router.get("/inspections/{inspection_id}/report.pdf")
def get_report_pdf(request: Request, inspection_id: str, lang: LangQuery = "es") -> Response:
    inspection, lg, branding = _load(request, inspection_id, lang)
    body = _guarded(lambda: render_pdf(build_report_view(inspection, lg, branding), branding))
    name = f"informe-{inspection_id[:FILENAME_ID_CHARS]}.pdf"
    headers = {**_NO_STORE, "Content-Disposition": f'attachment; filename="{name}"'}
    return Response(content=body, media_type="application/pdf", headers=headers)


@router.get("/inspections/{inspection_id}/report.json", response_model=ReportView)
def get_report_json(request: Request, inspection_id: str, lang: LangQuery = "es") -> Response:
    inspection, lg, branding = _load(request, inspection_id, lang)
    body = _guarded(lambda: build_report_view(inspection, lg, branding).model_dump_json())
    return Response(content=body, media_type="application/json", headers=_NO_STORE)
