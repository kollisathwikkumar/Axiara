"""Dedicated Provider Egress Gateway HTTP service.

Deploy as the ONLY container with outbound internet egress to DeepSeek (`api.deepseek.com`),
using minimal `GatewaySettings` (no API signing/OIDC/bridge/CORS/B2 config required).
Enforces shared PostgreSQL atomic rate limits, mandatory Shield clearance tokens, and strict schemas.
"""

from __future__ import annotations

import logging
import threading
from typing import Any, Literal

import httpx
from fastapi import FastAPI, Header, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from axiara.core.errors import AxiaraError
from axiara.db.session import configure_database, create_axiara_engine
from axiara.reason.gateway import ProviderEgressGateway
from axiara.reason.gateway_config import GatewaySettings, get_gateway_settings
from axiara.reason.schemas import (
    AlgebraInterpretProposal,
    AlgebraRepairProposal,
    CriticProposal,
    SqlRepairProposal,
)

logger = logging.getLogger("axiara.egress_gateway")
_MAX_GATEWAY_REQUEST_BYTES = 131_072  # 128 KiB

_RESPONSE_MODELS: dict[str, type[BaseModel]] = {
    "algebra_interpret": AlgebraInterpretProposal,
    "algebra_repair": AlgebraRepairProposal,
    "sql_repair": SqlRepairProposal,
    "critic": CriticProposal,
}


class ForwardChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope: dict[str, Any]
    clearance_token: str | None = Field(default=None, max_length=2048)
    rate_key: str = Field(default="global", min_length=1, max_length=256)


class ForwardProposalRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    envelope: dict[str, Any]
    response_model: Literal["algebra_interpret", "algebra_repair", "sql_repair", "critic"]
    response_schema_hint: str = Field(default="{}", max_length=8192)
    clearance_token: str | None = Field(default=None, max_length=2048)
    rate_key: str = Field(default="global", min_length=1, max_length=256)


def create_gateway_app(
    *,
    settings_override: GatewaySettings | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
) -> FastAPI:
    app = FastAPI(title="Axiara Provider Egress Gateway", docs_url=None, redoc_url=None, openapi_url=None)
    db_lock = threading.Lock()
    db_configured = False

    def _settings() -> GatewaySettings:
        nonlocal db_configured
        gs = settings_override if settings_override is not None else get_gateway_settings()
        if gs.gateway_quota_backend == "postgres" and not db_configured:
            with db_lock:
                if not db_configured:
                    configure_database(create_axiara_engine(gs.database_url, pool_size=4, max_overflow=4))
                    db_configured = True
        return gs

    if settings_override is not None and settings_override.gateway_quota_backend == "postgres":
        _settings()

    @app.middleware("http")
    async def security_headers_and_limits(request: Request, call_next):
        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                declared = int(raw_cl)
            except ValueError:
                declared = _MAX_GATEWAY_REQUEST_BYTES + 1
            if declared < 0 or declared > _MAX_GATEWAY_REQUEST_BYTES:
                resp = JSONResponse(
                    status_code=413,
                    content={"reason_code": "PAYLOAD_TOO_LARGE", "message": "Gateway payload too large"},
                )
                resp.headers["X-Content-Type-Options"] = "nosniff"
                resp.headers["X-Frame-Options"] = "DENY"
                resp.headers["Cache-Control"] = "no-store"
                resp.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
                resp.headers["Referrer-Policy"] = "no-referrer"
                return resp
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        response.headers["Content-Security-Policy"] = "default-src 'none'; frame-ancestors 'none'"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, _exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"reason_code": "GATEWAY_REQUEST_INVALID", "message": "Gateway request failed validation"},
        )

    @app.exception_handler(Exception)
    async def unhandled_error_handler(_request: Request, exc: Exception) -> JSONResponse:
        logger.error("Gateway unhandled error type=%s", type(exc).__name__)
        return JSONResponse(
            status_code=500,
            content={"reason_code": "GATEWAY_INTERNAL_ERROR", "message": "Gateway internal error"},
        )

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "axiara-egress-gateway"}

    @app.post("/v1/forward-chat")
    async def forward_chat(
        payload: ForwardChatRequest,
        x_axiara_gateway_secret: str | None = Header(default=None, alias="X-Axiara-Gateway-Secret"),
    ) -> JSONResponse:
        gw = ProviderEgressGateway(_settings(), transport=transport, use_remote=False)
        try:
            res = await gw.forward_chat(
                raw_envelope=payload.envelope,
                shared_secret=x_axiara_gateway_secret or "",
                clearance_token=payload.clearance_token or "",
                rate_key=payload.rate_key,
            )
            return JSONResponse(
                content={"content": res.content, "model": res.model, "tokens_used": res.tokens_used}
            )
        except AxiaraError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"reason_code": exc.reason_code, "message": exc.message},
            )

    @app.post("/v1/forward")
    async def forward(
        payload: ForwardProposalRequest,
        x_axiara_gateway_secret: str | None = Header(default=None, alias="X-Axiara-Gateway-Secret"),
    ) -> JSONResponse:
        model_cls = _RESPONSE_MODELS.get(payload.response_model)
        if model_cls is None:
            return JSONResponse(status_code=422, content={"reason_code": "UNKNOWN_RESPONSE_MODEL"})
        gw = ProviderEgressGateway(_settings(), transport=transport, use_remote=False)
        try:
            res, sha = await gw.forward(
                raw_envelope=payload.envelope,
                shared_secret=x_axiara_gateway_secret or "",
                response_model=model_cls,
                response_schema_hint=payload.response_schema_hint,
                clearance_token=payload.clearance_token,
                rate_key=payload.rate_key,
            )
            return JSONResponse(
                content={
                    "parsed": res.parsed.model_dump(mode="json") if res.parsed is not None else None,
                    "model": res.model,
                    "tokens_used": res.tokens_used,
                    "attempts": res.attempts,
                    "payload_sha256": sha,
                }
            )
        except AxiaraError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={"reason_code": exc.reason_code, "message": exc.message},
            )

    return app


app = create_gateway_app()
