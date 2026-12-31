"""FastAPI application factory with security headers, strict correlation IDs, rate limits, body caps, and structured logs."""

from __future__ import annotations

import hashlib
import json
import logging
import re
import threading
import time
import traceback
from collections import deque
from datetime import UTC, datetime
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
    conversations,
    events,
    evidence,
    exports,
    health,
    privacy,
    runs,
    sources,
)
from axiara.api.routes import settings as settings_route
from axiara.config import get_settings
from axiara.core.errors import AxiaraError

logger = logging.getLogger("axiara.api")
_CORRELATION_ID_RE = re.compile(r"^[A-Za-z0-9._\-]{1,64}$")
_EXEMPT_RATE_LIMIT_PATHS = frozenset({"/healthz", "/readyz", "/"})


class _StructuredApiRateLimiter:
    """Bounded per-key sliding-window rate limiter (defense-in-depth for non-LLM API routes)."""

    def __init__(self, *, max_buckets: int = 10_000) -> None:
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}
        self._max_buckets = max_buckets

    def check(self, key: str, *, limit_per_minute: int) -> tuple[bool, int]:
        now = time.monotonic()
        cutoff = now - 60.0
        with self._lock:
            if len(self._buckets) > self._max_buckets:
                stale = [k for k, dq in self._buckets.items() if not dq or dq[-1] < cutoff]
                for k in stale:
                    self._buckets.pop(k, None)
                if len(self._buckets) > self._max_buckets:
                    return False, 60
            dq = self._buckets.setdefault(key, deque())
            while dq and dq[0] < cutoff:
                dq.popleft()
            if len(dq) >= limit_per_minute:
                retry_after = max(1, int(60.0 - (now - dq[0])) + 1)
                return False, retry_after
            dq.append(now)
            return True, 0


def _rate_limit_key(request: Request) -> tuple[str, bool]:
    """Return a privacy-safe hashed rate-limit bucket key and whether it targets an auth endpoint."""
    client_host = request.client.host if request.client and request.client.host else "unknown"
    ws_id = (request.headers.get("X-Workspace-Id") or "").strip().lower()[:64]
    auth_hdr = request.headers.get("Authorization") or request.headers.get("X-Axiara-Assertion") or ""
    auth_sig = hashlib.sha256(auth_hdr.encode("utf-8")).hexdigest()[:16] if auth_hdr else "anon"
    is_auth_route = request.url.path == "/v1/auth/dev-token"
    raw = f"{client_host}|{ws_id}|{auth_sig}|{'auth' if is_auth_route else 'api'}"
    return hashlib.sha256(raw.encode("utf-8")).hexdigest(), is_auth_route


def _sanitize_correlation_id(raw: str | None) -> str:
    if raw and _CORRELATION_ID_RE.match(raw.strip()):
        return raw.strip()
    return str(uuid4())


def _log_access_event(
    *,
    method: str,
    path: str,
    status_code: int,
    duration_ms: float,
    correlation_id: str,
) -> None:
    """Emit structured JSON access log with zero query strings, bodies, headers, or tokens."""
    record = {
        "ts": datetime.now(UTC).isoformat(),
        "level": "ERROR" if status_code >= 500 else ("WARNING" if status_code >= 400 else "INFO"),
        "event": "http.request",
        "method": method,
        "path": path,
        "status_code": status_code,
        "duration_ms": round(duration_ms, 2),
        "correlation_id": correlation_id,
    }
    logger.info(json.dumps(record, separators=(",", ":"), sort_keys=True))


def _attach_security_headers(response, *, request_path: str, corr_id: str, is_https_env: bool) -> None:
    response.headers["X-Correlation-Id"] = corr_id
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Permissions-Policy"] = "camera=(), microphone=(), geolocation=()"
    response.headers["Cross-Origin-Opener-Policy"] = "same-origin"
    response.headers["Cross-Origin-Resource-Policy"] = "same-origin"
    if not request_path.startswith(("/docs", "/redoc")):
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers.setdefault("Cache-Control", "no-store")
    if is_https_env:
        response.headers["Strict-Transport-Security"] = "max-age=63072000; includeSubDomains"


def create_app() -> FastAPI:
    settings = get_settings()
    rate_limiter = _StructuredApiRateLimiter()
    is_https_env = settings.env in ("staging", "production")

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
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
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
        started = time.monotonic()

        # 1. Pre-check declared Content-Length against max_request_bytes
        max_bytes = settings.max_request_bytes
        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                declared = int(raw_cl)
            except ValueError:
                declared = max_bytes + 1
            if declared < 0 or declared > max_bytes:
                resp = JSONResponse(
                    status_code=413,
                    content={
                        "reason_code": "PAYLOAD_TOO_LARGE",
                        "message": "Request body exceeds maximum allowed size",
                        "correlation_id": corr_id,
                        "details": {},
                    },
                )
                _attach_security_headers(resp, request_path=request.url.path, corr_id=corr_id, is_https_env=is_https_env)
                _log_access_event(
                    method=request.method,
                    path=request.url.path,
                    status_code=413,
                    duration_ms=(time.monotonic() - started) * 1000.0,
                    correlation_id=corr_id,
                )
                return resp

        # 2. Guard chunked/undeclared request bodies against memory exhaustion
        if request.method.upper() not in ("GET", "HEAD", "OPTIONS"):
            total_received = 0
            orig_receive = request._receive

            async def _bounded_receive():
                nonlocal total_received
                message = await orig_receive()
                if message.get("type") == "http.request":
                    chunk = message.get("body") or b""
                    total_received += len(chunk)
                    if total_received > max_bytes:
                        raise _BodyTooLargeError
                return message

            request._receive = _bounded_receive

        # 3. Lightweight API rate limit (defense-in-depth; LLM quota stays in PostgresGatewayRateLimiter)
        if settings.api_rate_limit_enabled and request.url.path not in _EXEMPT_RATE_LIMIT_PATHS and request.method.upper() != "OPTIONS":
            bucket_key, is_auth_route = _rate_limit_key(request)
            limit = settings.api_auth_rate_limit_per_minute if is_auth_route else settings.api_rate_limit_per_minute
            allowed, retry_after = rate_limiter.check(bucket_key, limit_per_minute=limit)
            if not allowed:
                resp = JSONResponse(
                    status_code=429,
                    content={
                        "reason_code": "RATE_LIMITED",
                        "message": "Too many requests; please retry shortly",
                        "correlation_id": corr_id,
                        "details": {},
                    },
                    headers={"Retry-After": str(retry_after)},
                )
                _attach_security_headers(resp, request_path=request.url.path, corr_id=corr_id, is_https_env=is_https_env)
                _log_access_event(
                    method=request.method,
                    path=request.url.path,
                    status_code=429,
                    duration_ms=(time.monotonic() - started) * 1000.0,
                    correlation_id=corr_id,
                )
                return resp

        try:
            response = await call_next(request)
        except _BodyTooLargeError:
            response = JSONResponse(
                status_code=413,
                content={
                    "reason_code": "PAYLOAD_TOO_LARGE",
                    "message": "Request body exceeds maximum allowed size",
                    "correlation_id": corr_id,
                    "details": {},
                },
            )

        _attach_security_headers(response, request_path=request.url.path, corr_id=corr_id, is_https_env=is_https_env)
        _log_access_event(
            method=request.method,
            path=request.url.path,
            status_code=response.status_code,
            duration_ms=(time.monotonic() - started) * 1000.0,
            correlation_id=corr_id,
        )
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
        logger.error(
            json.dumps(
                {
                    "ts": datetime.now(UTC).isoformat(),
                    "level": "ERROR",
                    "event": "unhandled_exception",
                    "error_type": type(exc).__name__,
                    "location": top_loc,
                    "correlation_id": corr_id,
                },
                separators=(",", ":"),
                sort_keys=True,
            )
        )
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
    app.include_router(conversations.router)
    app.include_router(auth.router)
    app.include_router(settings_route.router)
    app.include_router(privacy.router)
    app.include_router(sources.router)
    app.include_router(contracts.router)
    app.include_router(runs.router)
    app.include_router(events.router)
    app.include_router(evidence.router)
    app.include_router(exports.router)

    return app


class _BodyTooLargeError(Exception):
    pass


app = create_app()
