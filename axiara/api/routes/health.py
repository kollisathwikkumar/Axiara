"""Health, readiness, and metadata endpoints."""

from __future__ import annotations

import duckdb
import sqlglot
import sympy
import z3
from fastapi import APIRouter, Depends
from sqlalchemy import text
from sqlalchemy.orm import Session

from axiara import __version__
from axiara.config import Settings, get_settings
from axiara.db.session import get_db

router = APIRouter(tags=["health"])


@router.get("/")
def root() -> dict[str, str]:
    return {
        "product": "Axiara",
        "web_app": "http://127.0.0.1:3000",
        "api_docs": "/docs",
        "health": "/healthz",
    }


@router.get("/healthz")
def healthz() -> dict[str, str]:
    return {"status": "ok", "service": "axiara-api", "version": __version__}


@router.get("/readyz")
def readyz(db: Session = Depends(get_db)) -> dict[str, str]:
    db.execute(text("SELECT 1"))
    return {"status": "ready", "database": "ok"}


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
