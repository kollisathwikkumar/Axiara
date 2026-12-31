"""Isolated Checker Runner service (deploy with network=none/internal-only, read-only rootfs, zero DB/B2/LLM secrets).

Runs Axiara Verify Algebra & SQL checks inside bounded disposable child processes with process-tree cleanup.
"""

from __future__ import annotations

import hmac
import os
from typing import Any

from fastapi import FastAPI, Header, Request
from fastapi.responses import JSONResponse

from axiara.core.errors import ValidationError
from axiara.verify.algebra.checker import SolutionBranch
from axiara.verify.algebra.worker import run_algebra_isolated
from axiara.verify.sql.sandbox import execute_sql_sandboxed

_MAX_RUNNER_REQUEST_BYTES = 54 * 1024 * 1024  # Bounded slightly above max ingestion snapshot size


def _require_secret(provided: str | None) -> JSONResponse | None:
    expected = os.getenv("AXIARA_CHECKER_RUNNER_SECRET", "")
    if len(expected) < 32:
        return JSONResponse(status_code=503, content={"reason_code": "RUNNER_NOT_CONFIGURED"})
    if not provided or not hmac.compare_digest(provided.encode("utf-8"), expected.encode("utf-8")):
        return JSONResponse(status_code=401, content={"reason_code": "RUNNER_AUTH_FAILED"})
    return None


def create_runner_app() -> FastAPI:
    app = FastAPI(title="Axiara Isolated Checker Runner", docs_url=None, redoc_url=None, openapi_url=None)

    @app.middleware("http")
    async def runner_security_headers(request: Request, call_next):
        raw_cl = request.headers.get("content-length")
        if raw_cl is not None:
            try:
                declared = int(raw_cl)
            except ValueError:
                declared = _MAX_RUNNER_REQUEST_BYTES + 1
            if declared < 0 or declared > _MAX_RUNNER_REQUEST_BYTES:
                resp = JSONResponse(
                    status_code=413,
                    content={"ok": False, "reason_code": "PAYLOAD_TOO_LARGE", "is_infra_error": False},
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

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok", "service": "axiara-checker-runner"}

    @app.post("/v1/check/algebra")
    def check_algebra(
        payload: dict[str, Any],
        x_axiara_runner_secret: str | None = Header(default=None, alias="X-Axiara-Runner-Secret"),
    ) -> JSONResponse:
        denied = _require_secret(x_axiara_runner_secret)
        if denied is not None:
            return denied
        try:
            branches = [SolutionBranch(**b) for b in payload["candidate_branches"]]
            report = run_algebra_isolated(
                variable=str(payload["variable"]),
                parameters=list(payload.get("parameters", [])),
                predicate=str(payload["predicate"]),
                domain_constraints=list(payload.get("domain_constraints", [])),
                candidate_branches=branches,
                timeout_seconds=min(max(int(payload.get("timeout_seconds", 10)), 1), 120),
                memory_mb=min(max(int(payload.get("memory_mb", 512)), 64), 2048),
            )
            return JSONResponse(
                content={
                    "ok": True,
                    "status": report.status,
                    "reason_code": report.reason_code,
                    "engine_version": report.engine_version,
                    "variable": report.variable,
                    "parameters": report.parameters,
                    "denominators": report.denominators,
                    "obligations": [o.__dict__ for o in report.obligations],
                    "sympy_summary": report.sympy_summary,
                    "canonical_encoding": report.canonical_encoding,
                    "branch_overlaps": report.branch_overlaps,
                }
            )
        except ValidationError as exc:
            return JSONResponse(
                status_code=422,
                content={"ok": False, "reason_code": exc.reason_code, "message": exc.message},
            )
        except Exception:
            return JSONResponse(status_code=500, content={"ok": False, "reason_code": "CHECKER_RUNNER_ERROR"})

    @app.post("/v1/check/sql")
    def check_sql(
        payload: dict[str, Any],
        x_axiara_runner_secret: str | None = Header(default=None, alias="X-Axiara-Runner-Secret"),
    ) -> JSONResponse:
        denied = _require_secret(x_axiara_runner_secret)
        if denied is not None:
            return denied
        try:
            res = execute_sql_sandboxed(
                sql=str(payload["sql"]),
                table_name=str(payload["table_name"]),
                columns=list(payload["columns"]),
                rows=list(payload.get("rows", [])),
                timeout_seconds=min(max(int(payload.get("timeout_seconds", 15)), 1), 120),
                memory_mb=min(max(int(payload.get("memory_mb", 256)), 32), 1024),
                max_rows=min(max(int(payload.get("max_rows", 1000)), 1), 10_000),
            )
            return JSONResponse(
                content={
                    "ok": res.ok,
                    "columns": res.columns,
                    "rows": res.rows,
                    "truncated": res.truncated,
                    "engine_version": res.engine_version,
                    "error_code": res.error_code,
                    "is_infra_error": res.is_infra_error,
                }
            )
        except Exception:
            return JSONResponse(status_code=500, content={"ok": False, "error_code": "CHECKER_RUNNER_ERROR", "is_infra_error": True})

    return app


app = create_runner_app()
