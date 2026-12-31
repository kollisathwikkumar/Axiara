"""Workspace settings, LLM config, and on-demand storage probe routes (Python single authority)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

from fastapi import APIRouter, Depends
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from axiara.api.schemas import WorkspaceSettingsPatchRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import AxiaraError, NotFoundError, RateLimitError, ValidationError
from axiara.core.types import Role
from axiara.db.models import (
    AuditEvent,
    Conversation,
    PrivacyDecisionRecord,
    PrivacyPolicy,
    Run,
    Workspace,
    WorkspaceSettings,
)
from axiara.db.session import get_db
from axiara.storage.factory import create_object_store
from axiara.trace.audit import log_audit_event

router = APIRouter(prefix="/v1", tags=["settings"])

ALLOWED_MODELS: tuple[str, ...] = ("deepseek-chat", "deepseek-reasoner")


def _resolve_model(db: Session, tenant_id, settings: Settings) -> str:
    row = db.get(WorkspaceSettings, tenant_id)
    if row is not None and row.llm_model in ALLOWED_MODELS:
        return row.llm_model
    return settings.deepseek_model


@router.get("/llm/config")
def get_llm_config(
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_MANAGE)
    return {
        "provider": "deepseek",
        "configured": settings.deepseek_configured,
        "model": _resolve_model(db, ctx.tenant_id, settings),
        "available_models": list(ALLOWED_MODELS),
    }


@router.post("/storage/check")
def check_storage_round_trip(
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_MANAGE)
    # Lock workspace row to enforce rate limit atomically (1/min, 10/day).
    db.execute(select(Workspace.id).where(Workspace.id == ctx.tenant_id).with_for_update())
    now = datetime.now(UTC)
    recent_min = db.execute(
        select(func.count(AuditEvent.id)).where(
            AuditEvent.tenant_id == ctx.tenant_id,
            AuditEvent.action == "storage.check",
            AuditEvent.created_at >= now - timedelta(minutes=1),
        )
    ).scalar_one()
    recent_day = db.execute(
        select(func.count(AuditEvent.id)).where(
            AuditEvent.tenant_id == ctx.tenant_id,
            AuditEvent.action == "storage.check",
            AuditEvent.created_at >= now - timedelta(days=1),
        )
    ).scalar_one()
    if int(recent_min) >= 1 or int(recent_day) >= 10:
        raise RateLimitError("RATE_LIMITED", "Storage check rate limit exceeded")

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="storage.check",
        resource_type="storage",
        resource_id=settings.object_store_backend,
        correlation_id=ctx.correlation_id,
        metadata={"backend": settings.object_store_backend},
    )
    db.commit()

    store = create_object_store(settings)
    probe_bytes = f"axiara-probe-{uuid4().hex}".encode("ascii")
    obj = store.put_bytes(tenant_id=str(ctx.tenant_id), category="storage-check", data=probe_bytes, suffix=".txt")
    try:
        actual = store.get_bytes(obj.object_ref, expected_sha256=obj.sha256)
        if actual != probe_bytes:
            raise AxiaraError("STORAGE_CHECK_FAILED", "Storage round-trip content mismatch", status_code=502)
    finally:
        store.delete_object(obj.object_ref)
    return {
        "status": "ok",
        "backend": settings.object_store_backend,
        "checks": ["write", "read", "sha256", "delete"],
    }


@router.get("/settings")
def get_workspace_settings(
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    ws = db.get(Workspace, ctx.tenant_id)
    if ws is None:
        raise NotFoundError("WORKSPACE_NOT_FOUND", "Workspace not found")
    pol = db.execute(
        select(PrivacyPolicy)
        .where(PrivacyPolicy.tenant_id == ctx.tenant_id)
        .order_by(PrivacyPolicy.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    since = datetime.now(UTC) - timedelta(days=1)
    conversations = int(
        db.execute(
            select(func.count(Conversation.id)).where(
                Conversation.tenant_id == ctx.tenant_id,
                Conversation.user_id == ctx.principal.user_id,
            )
        ).scalar_one()
    )
    runs = int(
        db.execute(select(func.count(Run.id)).where(Run.tenant_id == ctx.tenant_id)).scalar_one()
    )
    decisions_24h = int(
        db.execute(
            select(func.count(PrivacyDecisionRecord.id)).where(
                PrivacyDecisionRecord.tenant_id == ctx.tenant_id,
                PrivacyDecisionRecord.created_at >= since,
            )
        ).scalar_one()
    )
    redactions_24h = int(
        db.execute(
            select(func.count(PrivacyDecisionRecord.id)).where(
                PrivacyDecisionRecord.tenant_id == ctx.tenant_id,
                PrivacyDecisionRecord.decision == "ALLOW_FILTERED_CHAT",
                PrivacyDecisionRecord.created_at >= since,
            )
        ).scalar_one()
    )

    is_viewer = ctx.role == Role.VIEWER
    shield_out: dict[str, object] | None = None
    if pol is not None:
        shield_out = {
            "policy_version": pol.version,
            "allow_external_inference": pol.allow_external_inference,
            "allow_public_chat": pol.allow_public_chat,
        }
        if not is_viewer:
            shield_out.update(
                {
                    "allow_exact_math_coefficients": pol.allow_exact_math_coefficients,
                    "allow_abstract_sql_schema": pol.allow_abstract_sql_schema,
                    "allowed_classifications": list(pol.allowed_classifications or []),
                    "retention_days": pol.retention_days,
                }
            )

    return {
        "workspace": {
            "id": str(ws.id),
            "slug": ws.slug,
            "name": ws.name,
            "role": ctx.role.value,
            "created_at": ws.created_at.isoformat(),
        },
        "llm": {
            "provider": "deepseek",
            "configured": settings.deepseek_configured,
            "model": _resolve_model(db, ctx.tenant_id, settings),
            "available_models": list(ALLOWED_MODELS),
        },
        "shield": shield_out,
        "usage": {
            "conversations": conversations,
            "runs": runs,
            "decisions_24h": decisions_24h,
            "redactions_24h": redactions_24h,
        },
    }


@router.patch("/settings")
def patch_workspace_settings(
    body: WorkspaceSettingsPatchRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_MANAGE)
    if body.name is None and body.llm_model is None:
        raise ValidationError("INVALID_SETTINGS", "Provide at least one setting field to update")

    ws = db.execute(
        select(Workspace).where(Workspace.id == ctx.tenant_id).with_for_update()
    ).scalar_one_or_none()
    if ws is None:
        raise NotFoundError("WORKSPACE_NOT_FOUND", "Workspace not found")

    if body.name is not None:
        cleaned = body.name.strip()
        if not cleaned:
            raise ValidationError("INVALID_WORKSPACE_NAME", "Workspace name cannot be empty")
        ws.name = cleaned

    if body.llm_model is not None:
        if body.llm_model not in ALLOWED_MODELS:
            raise ValidationError("INVALID_MODEL", "Unsupported model identifier")
        ws_set = db.get(WorkspaceSettings, ctx.tenant_id)
        if ws_set is None:
            ws_set = WorkspaceSettings(
                tenant_id=ctx.tenant_id,
                llm_model=body.llm_model,
                updated_by=ctx.principal.user_id,
            )
            db.add(ws_set)
        else:
            ws_set.llm_model = body.llm_model
            ws_set.updated_by = ctx.principal.user_id
            ws_set.updated_at = datetime.now(UTC)

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="workspace.settings_updated",
        resource_type="workspace",
        resource_id=str(ctx.tenant_id),
        correlation_id=ctx.correlation_id,
        metadata={},
    )
    db.flush()
    payload: dict[str, object] = {
        "workspace": {
            "id": str(ws.id),
            "slug": ws.slug,
            "name": ws.name,
            "role": ctx.role.value,
            "created_at": ws.created_at.isoformat(),
        },
        "llm": {
            "provider": "deepseek",
            "configured": settings.deepseek_configured,
            "model": _resolve_model(db, ctx.tenant_id, settings),
            "available_models": list(ALLOWED_MODELS),
        },
    }
    db.commit()
    return payload
