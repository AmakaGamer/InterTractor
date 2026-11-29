"""FastAPI application factory (slot C).

Run on the LAN so the phone can reach it:
    uvicorn rodi.api:app --host 0.0.0.0 --port 8000
"""

from __future__ import annotations

import contextlib
import threading
from collections.abc import Callable
from typing import Literal

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from starlette.datastructures import Headers
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from rodi.api.errors import error_response, register_error_handlers
from rodi.api.intake_routes import router as intake_router
from rodi.api.jobs import JobRegistry
from rodi.api.report_routes import router as report_router
from rodi.api.routes import router
from rodi.api.settings import ApiSettings, get_settings
from rodi.api.store import (
    DamageNotFound,
    InspectionNotFound,
    InspectionStore,
    StoreCorrupt,
    StoreError,
    StoreWriteFailed,
)
from rodi.api.uploads import request_cap_bytes
from rodi.config import get_settings as get_core_settings
from rodi.contracts import SCHEMA_VERSION
from rodi.services import Services, get_services

API_VERSION = "0.1.0"


class HealthResponse(BaseModel):
    """Liveness answer used by the app's connection check."""

    status: Literal["ok"] = "ok"
    service: str = "rodi-vision-api"
    version: str = API_VERSION
    schema_version: str = SCHEMA_VERSION
    mocks: bool
    mocked: list[str]


def _register_store_handlers(app: FastAPI) -> None:
    @app.exception_handler(InspectionNotFound)
    async def not_found(_: Request, __: InspectionNotFound) -> JSONResponse:
        return error_response(404, "not_found", "Unknown inspection")

    @app.exception_handler(DamageNotFound)
    async def damage_not_found(_: Request, __: DamageNotFound) -> JSONResponse:
        return error_response(404, "not_found", "Unknown damage")

    @app.exception_handler(StoreCorrupt)
    @app.exception_handler(StoreWriteFailed)
    async def store_failed(_: Request, __: StoreError) -> JSONResponse:
        return error_response(500, "store_failed", "Could not read or write the inspection")


_BODY_METHODS = frozenset({"POST", "PUT", "PATCH"})


class _BodyTooLargeError(Exception):
    """Raised inside ``receive`` once the streamed body passes the cap."""


class RequestSizeLimitMiddleware:
    """Pure ASGI cap on request bodies: checks Content-Length, then counts the bytes actually received.

    Counting covers chunked bodies and lying Content-Length headers. FastAPI turns body-parser errors into a 400, so
    once the cap is passed any response the app starts is replaced by the typed 413.
    """

    def __init__(self, app: ASGIApp, cap_bytes: int) -> None:
        self._app = app
        self._cap_bytes = cap_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["method"] not in _BODY_METHODS:
            await self._app(scope, receive, send)
            return
        declared = Headers(scope=scope).get("content-length", "")
        if declared.isdigit() and int(declared) > self._cap_bytes:
            await self._reject(scope, receive, send)
            return
        await self._run_counted(scope, receive, send)

    async def _run_counted(self, scope: Scope, receive: Receive, send: Send) -> None:
        received_bytes = 0
        exceeded = False
        responded = False

        async def counting_receive() -> Message:
            nonlocal received_bytes, exceeded
            message = await receive()
            if message["type"] == "http.request":
                received_bytes += len(message.get("body", b""))
                if received_bytes > self._cap_bytes:
                    exceeded = True
                    raise _BodyTooLargeError
            return message

        async def guarded_send(message: Message) -> None:
            nonlocal responded
            if exceeded:
                if not responded and message["type"] == "http.response.start":
                    responded = True
                    await self._reject(scope, receive, send)
                return
            if message["type"] == "http.response.start":
                responded = True
            await send(message)

        with contextlib.suppress(_BodyTooLargeError):
            await self._app(scope, counting_receive, guarded_send)
        if exceeded and not responded:
            await self._reject(scope, receive, send)

    @staticmethod
    async def _reject(scope: Scope, receive: Receive, send: Send) -> None:
        response = error_response(413, "too_large", "Request body is too large")
        await response(scope, receive, send)


def _register_size_limit(app: FastAPI, cap_bytes: int) -> None:
    app.add_middleware(RequestSizeLimitMiddleware, cap_bytes=cap_bytes)


def create_app(
    settings: ApiSettings | None = None,
    services: Services | None = None,
    id_factory: Callable[[], str] | None = None,
) -> FastAPI:
    """Build the API. Tests inject ``settings``/``services``/``id_factory``; production reads env."""
    cfg = settings or get_settings()
    app = FastAPI(title="Rodi Vision API", version=API_VERSION)
    app.state.settings = cfg
    app.state.services = services or get_services()
    app.state.store = (
        InspectionStore(cfg.inspections_dir, id_factory)
        if id_factory
        else InspectionStore(cfg.inspections_dir)
    )
    # Evidence root: C's own setting wins, else A's output_dir (where rodi.damage writes l5/ frames and crops).
    app.state.artifacts_dir = cfg.artifacts_dir or get_core_settings().output_dir
    app.state.registry = JobRegistry(max_pending=cfg.max_pending_jobs)
    app.state.semaphore = threading.Semaphore(cfg.max_concurrent_jobs)
    _register_size_limit(app, request_cap_bytes(cfg))

    if cfg.cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=cfg.cors_origins,
            allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
            allow_headers=["*"],
        )

    register_error_handlers(app)
    _register_store_handlers(app)
    app.include_router(router)
    app.include_router(report_router)
    app.include_router(intake_router)

    @app.get("/health", response_model=HealthResponse)
    async def health(request: Request) -> HealthResponse:
        mocked = sorted(request.app.state.services.mocked)
        return HealthResponse(mocks=bool(mocked), mocked=mocked)

    return app
