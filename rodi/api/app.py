"""FastAPI application factory (slot C).

Run on the LAN so the phone can reach it:
    uvicorn rodi.api:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import logging
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.exceptions import HTTPException as StarletteHTTPException

from rodi.api.settings import ApiSettings, get_settings

logger = logging.getLogger(__name__)

API_VERSION = "0.1.0"


class HealthResponse(BaseModel):
    """Liveness answer used by the app's connection check."""

    status: Literal["ok"] = "ok"
    service: str = "rodi-vision-api"
    version: str = API_VERSION
    mocks: bool


class ApiError(BaseModel):
    """Typed error body (never a stack trace)."""

    code: str
    message: str
    element_id: str | None = None


def _error(status_code: int, code: str, message: str) -> JSONResponse:
    return JSONResponse(status_code=status_code, content=ApiError(code=code, message=message).model_dump())


def create_app(settings: ApiSettings | None = None) -> FastAPI:
    """Build the API. Pass ``settings`` in tests; production reads them from the environment."""
    cfg = settings or get_settings()
    app = FastAPI(title="Rodi Vision API", version=API_VERSION)

    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_methods=["GET", "POST"],
            allow_headers=["*"],
        )

    @app.exception_handler(StarletteHTTPException)
    async def http_error(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        return _error(exc.status_code, f"http_{exc.status_code}", str(exc.detail))

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        return _error(422, "invalid_request", f"{len(exc.errors())} invalid field(s)")

    @app.exception_handler(Exception)
    async def unexpected_error(request: Request, _: Exception) -> JSONResponse:
        logger.exception("Unhandled error on %s %s", request.method, request.url.path)
        return _error(500, "internal_error", "Unexpected server error")

    @app.get("/health", response_model=HealthResponse)
    async def health() -> HealthResponse:
        return HealthResponse(mocks=cfg.mocks)

    return app
