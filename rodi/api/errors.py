"""Typed API errors: every failure leaves as ``contracts.ApiError`` JSON, never a stack trace."""

from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from rodi.contracts import ApiError

logger = logging.getLogger(__name__)


class ApiProblem(Exception):
    """Raise from routes/helpers to answer with a specific status and machine code."""

    def __init__(self, status_code: int, code: str, message: str, element_id: str | None = None) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.element_id = element_id


def error_response(status_code: int, code: str, message: str, element_id: str | None = None) -> JSONResponse:
    """Build the JSON body for an ``ApiError``."""
    body = ApiError(code=code, message=message, element_id=element_id)
    return JSONResponse(status_code=status_code, content=body.model_dump(mode="json"))


_HTTP_MESSAGES = {
    400: "Bad request",
    404: "Not found",
    405: "Method not allowed",
    413: "Request body is too large",
    415: "Unsupported media type",
    422: "Invalid request",
}


def _http_message(status_code: int) -> str:
    """Fixed text per status: never echo ``exc.detail`` (it can carry request-derived text)."""
    return _HTTP_MESSAGES.get(status_code, "Request failed")


MAX_REPORTED_ERRORS = 8  # fields listed in a 422 message; keeps the body small
MAX_ERROR_FIELD_CHARS = 120  # per-field cap (loc path + pydantic msg)


def validation_message(errors: Sequence[Mapping[str, Any]]) -> str:
    """``loc: msg`` per failing field. Only paths and pydantic's generic text: never the submitted values."""
    parts: list[str] = []
    for err in errors[:MAX_REPORTED_ERRORS]:
        loc = ".".join(str(p) for p in err.get("loc", ()))
        parts.append(f"{loc}: {err.get('msg', 'invalid')}"[:MAX_ERROR_FIELD_CHARS])
    extra = len(errors) - MAX_REPORTED_ERRORS
    if extra > 0:
        parts.append(f"(+{extra} more)")
    return "; ".join(parts) or "Invalid request"


def register_error_handlers(app: FastAPI) -> None:
    """Install the handlers mapping every exception to a typed ``ApiError`` body."""

    @app.exception_handler(ApiProblem)
    async def api_problem(_: Request, exc: ApiProblem) -> JSONResponse:
        return error_response(exc.status_code, exc.code, exc.message, exc.element_id)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return error_response(exc.status_code, f"http_{exc.status_code}", _http_message(exc.status_code))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return error_response(422, "invalid_request", validation_message(exc.errors()))

    @app.exception_handler(ValidationError)
    async def model_validation_error(_: Request, exc: ValidationError) -> JSONResponse:
        # A contract model rejected a value inside a handler (e.g. a manual edit): the caller's input is at fault.
        return error_response(422, "invalid_request", validation_message(exc.errors(include_input=False)))

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, _: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return error_response(500, "internal_error", "Unexpected server error")
