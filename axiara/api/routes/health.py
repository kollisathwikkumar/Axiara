"""Liveness (/healthz), deep cached readiness (/readyz), and metadata (/v1/meta) endpoints."""

from __future__ import annotations

import threading
import time
from uuid import uuid4

import duckdb
import httpx
import sqlglot
import sympy
import z3
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.orm import Session

from axiara import __version__
from axiara.config import Settings, get_settings
from axiara.db.session import get_db
from axiara.storage.factory import create_object_store

router = APIRouter(tags=["health"])

REQUIRED_SCHEMA_REVISION = "0006_production_hardening"

_probe_lock = threading.Lock()
_storage_probe_cache: tuple[float, str, str] | None = None  # (ts, backend, status)
_runner_probe_cache: tuple[float, str, str] | None = None   # (ts, url, status)


def reset_readiness_caches() -> None:
    global _storage_probe_cache, _runner_probe_cache
    with _probe_lock:
        _storage_probe_cache = None
        _runner_probe_cache = None


def _cached_storage_probe(settings: Settings) -> str:
    global _storage_probe_cache
    now = time.monotonic()
    with _probe_lock:
        if (
            _storage_probe_cache is not None
            and _storage_probe_cache[1] == settings.object_store_backend
            and (now - _storage_probe_cache[0]) < settings.storage_probe_cache_seconds
        ):
            return _storage_probe_cache[2]

    status_val = "error"
    try:
        store = create_object_store(settings)
        probe_bytes = f"readyz-{uuid4().hex}".encode("ascii")
        obj = store.put_bytes(
            tenant_id="00000000-0000-0000-0000-000000000000",
            category="readiness-probe",
            data=probe_bytes,
            suffix=".txt",
        )
        try:
            got = store.get_bytes(obj.object_ref, expected_sha256=obj.sha256)
            status_val = "ok" if got == probe_bytes else "integrity_mismatch"
        finally:
            store.delete_object(obj.object_ref)
    except Exception:
        status_val = "error"

    with _probe_lock:
        _storage_probe_cache = (now, settings.object_store_backend, status_val)
    return status_val


def _cached_runner_probe(settings: Settings) -> str:
    global _runner_probe_cache
    if settings.sandbox_backend != "remote_runner":
        return "local_subprocess"
    url = settings.checker_runner_url.rstrip("/")
    now = time.monotonic()
    with _probe_lock:
        if (
            _runner_probe_cache is not None
            and _runner_probe_cache[1] == url
            and (now - _runner_probe_cache[0]) < settings.readiness_cache_seconds
        ):
            return _runner_probe_cache[2]
    try:
        with httpx.Client(timeout=3.0, trust_env=False, follow_redirects=False) as client:
            resp = client.get(f"{url}/healthz")
            status_val = "ok" if resp.status_code == 200 else "error"
    except httpx.HTTPError:
        status_val = "error"
    with _probe_lock:
        _runner_probe_cache = (now, url, status_val)
    return status_val


@router.get("/")
def root(settings: Settings = Depends(get_settings)) -> dict[str, str]:
    payload: dict[str, str] = {
        "product": "Axiara",
        "health": "/healthz",
    }
    if not settings.is_production:
        payload["web_app"] = "http://127.0.0.1:3000"
        payload["api_docs"] = "/docs"
    return payload


@router.get("/healthz")
def healthz() -> dict[str, str]:
    """Cheap process liveness check (never hits DB or external storage)."""
    return {"status": "ok", "service": "axiara-api", "version": __version__}


@router.get("/readyz")
def readyz(
    db: Session = Depends(get_db),
    settings: Settings = Depends(get_settings),
) -> JSONResponse:
    checks: dict[str, object] = {}
    ok = True

    # 1. Auth & signing configuration check (fail closed with 503 on malformed keyrings)
    eff_auth = settings.effective_auth_mode
    checks["auth_mode"] = eff_auth
    if eff_auth in ("bridge", "hybrid"):
        try:
            b_ring = settings.parse_bridge_keyring()
            bridge_ok = bool(b_ring and settings.bridge_active_kid in b_ring) if settings.bridge_active_kid else bool(b_ring)
        except Exception:
            bridge_ok = False
        checks["bridge"] = "ok" if bridge_ok else "misconfigured"
        if not bridge_ok:
            ok = False
    if settings.enable_manifest_signing:
        try:
            s_ring = settings.parse_signing_keyring()
            sig_ok = bool(s_ring and (not settings.signing_active_kid or settings.signing_active_kid in s_ring))
        except Exception:
            sig_ok = False
        checks["manifest_signing"] = "ok" if sig_ok else "misconfigured"
        if not sig_ok:
            ok = False
    else:
        checks["manifest_signing"] = "disabled"

    # 2. Database connectivity, exact migration revision, and least-privilege role check
    try:
        db.execute(text("SELECT 1"))
        checks["database"] = "ok"
    except Exception:
        checks["database"] = "error"
        ok = False

    if checks["database"] == "ok":
        try:
            ver = db.execute(text("SELECT version_num FROM alembic_version LIMIT 1")).scalar_one_or_none()
            schema_ver = str(ver or "unknown")
            checks["schema_version"] = schema_ver
            if schema_ver != REQUIRED_SCHEMA_REVISION:
                checks["schema_status"] = "mismatch"
                ok = False
            else:
                checks["schema_status"] = "ok"

            role_row = db.execute(
                text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
            ).one()
            if bool(role_row[0]) or bool(role_row[1]):
                checks["db_role"] = "privileged_forbidden"
                ok = False
            else:
                checks["db_role"] = "least_privilege"
        except Exception:
            checks["schema_status"] = "error"
            ok = False

        # 3. Queue depth/age and active worker heartbeat checks
        try:
            qh = db.execute(text("SELECT pending_count, leased_count, oldest_pending_age_seconds FROM axiara_queue_health()")).one()
            oldest_age = float(qh[2] or 0.0)
            checks["queue"] = {
                "status": "ok" if (not settings.effective_require_active_worker or oldest_age <= settings.max_queue_age_seconds) else "backlogged",
                "pending": int(qh[0]),
                "leased": int(qh[1]),
                "oldest_pending_age_seconds": round(oldest_age, 2),
            }
            if settings.effective_require_active_worker and oldest_age > settings.max_queue_age_seconds:
                ok = False
        except Exception:
            checks["queue"] = {"status": "error"}
            ok = False

        try:
            wh = db.execute(
                text("SELECT active_workers, freshest_heartbeat_age_seconds FROM axiara_worker_health(:max_age)"),
                {"max_age": settings.worker_heartbeat_max_age_seconds},
            ).one()
            active_workers = int(wh[0])
            freshest = float(wh[1])
            if active_workers > 0:
                checks["workers"] = {"status": "ok", "active": active_workers, "freshest_age_seconds": round(freshest, 2)}
            elif settings.effective_require_active_worker:
                checks["workers"] = {"status": "no_active_workers", "active": 0, "freshest_age_seconds": round(freshest, 2)}
                ok = False
            else:
                checks["workers"] = {"status": "none_detected", "active": 0, "freshest_age_seconds": round(freshest, 2)}
        except Exception:
            checks["workers"] = {"status": "error"}
            ok = False

    # 4. Bounded cached real storage write/read/sha256/delete round-trip probe
    storage_status = _cached_storage_probe(settings)
    checks["storage"] = storage_status
    checks["storage_backend"] = settings.object_store_backend
    if storage_status != "ok":
        ok = False

    # 5. Sandbox checker runner health (when remote_runner is configured)
    sandbox_status = _cached_runner_probe(settings)
    checks["sandbox"] = sandbox_status
    if settings.sandbox_backend == "remote_runner" and sandbox_status != "ok":
        ok = False

    if settings.is_production:
        queue_info = checks.get("queue")
        workers_info = checks.get("workers")
        public_checks: dict[str, object] = {
            "status": "ready" if ok else "not_ready",
            "database": checks.get("database", "error"),
            "schema_status": checks.get("schema_status", "error"),
            "storage": checks.get("storage", "error"),
            "sandbox": checks.get("sandbox", "error"),
            "queue": {"status": queue_info.get("status", "error") if isinstance(queue_info, dict) else "error"},
            "workers": {"status": workers_info.get("status", "error") if isinstance(workers_info, dict) else "error"},
        }
        return JSONResponse(status_code=200 if ok else 503, content=public_checks)

    return JSONResponse(
        status_code=200 if ok else 503,
        content={"status": "ready" if ok else "not_ready", **checks},
    )


@router.get("/v1/meta")
def meta(settings: Settings = Depends(get_settings)) -> dict[str, object]:
    verify_info: dict[str, object] = {
        "name": "Axiara Verify",
        "adapters": ["algebra", "sql"],
    }
    if not settings.is_production:
        verify_info.update(
            {
                "z3_version": z3.get_version_string(),
                "sympy_version": sympy.__version__,
                "sqlglot_version": sqlglot.__version__,
                "duckdb_version": duckdb.__version__,
            }
        )
    return {
        "product": "Axiara",
        "version": __version__,
        "environment": settings.env,
        "components": {
            "ai_engine": {
                "name": "Axiara Reason",
                "provider": "deepseek",
                "configured": settings.deepseek_configured,
                "mode": "deepseek_or_local" if settings.deepseek_configured else "local_only",
                "model": settings.deepseek_model,
            },
            "verification_engine": verify_info,
            "evidence_system": {
                "name": "Axiara Trace",
                "statuses": ["PROVED_SCOPED", "TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"],
            },
            "privacy_layer": {"name": "Axiara Shield", "default_egress": "deny"},
        },
    }
