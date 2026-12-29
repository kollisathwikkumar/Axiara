"""FastAPI application factory with security headers, strict correlation IDs, and redacted errors."""

from __future__ import annotations

import logging
import re
import traceback
from uuid import uuid4

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from axiara import __version__
from axiara.api.routes import (
    ask,
    auth,
    contracts,
    events,
    evidence,
    exports,
    health,
    privacy,
    runs,
    sources,
)
from axiara.config import get_settings
from axiara.core.errors import AxiaraError

logger = logging.getLogger("axiara.api")
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")


def _sanitize_correlation_id(raw: str | None) -> str:
    if raw and _CORRELATION_ID_RE.match(raw.strip()):
        return raw.strip()
    return str(uuid4())


def create_app() -> FastAPI:
    settings = get_settings()
    app = FastAPI(
        title="Axiara Verification Backend",
        version=__version__,
        description=(
            "Evidence-first verification backend powered by **Axiara Reason**, "
            "**Axiara Verify**, **Axiara Trace**, and **Axiara Shield**."
        ),
        docs_url=None if settings.is_production else "/docs",
        redoc_url=None if settings.is_production else "/redoc",
        openapi_url=None if settings.is_production else "/openapi.json",
    )

    # Strict CORS allowlist
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins_list,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Workspace-Id",
            "X-Correlation-Id",
            "Idempotency-Key",
            "Last-Event-ID",
        ],
    )

    @app.middleware("http")
    async def security_headers_and_correlation(request: Request, call_next):
        corr_id = _sanitize_correlation_id(request.headers.get("X-Correlation-Id"))
        request.state.correlation_id = corr_id
        response = await call_next(request)
        response.headers["X-Correlation-Id"] = corr_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
        if not request.url.path.startswith(("/docs", "/redoc")):
            response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
            response.headers.setdefault("Cache-Control", "no-store")
        if settings.is_production:
            response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"
        return response

    @app.exception_handler(AxiaraError)
    async def axiara_error_handler(request: Request, exc: AxiaraError) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", None)
        return JSONResponse(
            status_code=exc.status_code,
            content={
                "reason_code": exc.reason_code,
                "message": exc.message,
                "correlation_id": corr_id,
                "details": exc.details,
            },
        )

    @app.exception_handler(RequestValidationError)
    async def pydantic_error_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", None)
        safe_errors = [{"loc": list(e.get("loc", [])), "msg": str(e.get("msg", ""))} for e in exc.errors()[:10]]
        return JSONResponse(
            status_code=422,
            content={
                "reason_code": "REQUEST_VALIDATION_FAILED",
                "message": "Request payload failed strict validation",
                "correlation_id": corr_id,
                "details": {"errors": safe_errors},
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(request: Request, exc: Exception) -> JSONResponse:
        corr_id = getattr(request.state, "correlation_id", None)
        # Log sanitized frame locations ONLY (never local vars, request bodies, or raw exception strings)
        frames = traceback.extract_tb(exc.__traceback__)
        top_loc = f"{frames[-1].filename}:{frames[-1].lineno}:{frames[-1].name}" if frames else "unknown"
        logger.error("Unhandled error type=%s loc=%s correlation_id=%s", type(exc).__name__, top_loc, corr_id)
        return JSONResponse(
            status_code=500,
            content={
                "reason_code": "INTERNAL_ERROR",
                "message": "An unexpected internal error occurred",
                "correlation_id": corr_id,
                "details": {},
            },
        )

    app.include_router(health.router)
    app.include_router(ask.router)
    app.include_router(auth.router)
    app.include_router(privacy.router)
    app.include_router(sources.router)
    app.include_router(contracts.router)
    app.include_router(runs.router)
    app.include_router(events.router)
    app.include_router(evidence.router)
    app.include_router(exports.router)

    return app


app = create_app()
