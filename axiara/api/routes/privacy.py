"""Axiara Shield privacy policy, preview, decision history, and audit routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.api.schemas import PrivacyPolicyUpdateRequest, PrivacyPreviewRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.db.models import AuditEvent, PrivacyDecisionRecord, PrivacyPolicy, Workspace
from axiara.db.session import get_db
from axiara.shield.policy import PolicyConfig, evaluate_egress
from axiara.shield.projection import project_math_task, project_sql_task
from axiara.trace.audit import log_audit_event

router = APIRouter(prefix="/v1", tags=["privacy & audit"])


def _get_latest_policy(db: Session, tenant_id) -> PrivacyPolicy | None:
    return db.execute(
        select(PrivacyPolicy)
        .where(PrivacyPolicy.tenant_id == tenant_id)
        .order_by(PrivacyPolicy.version.desc())
        .limit(1)
    ).scalar_one_or_none()


@router.get("/privacy/policy")
def get_privacy_policy(
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_READ)
    pol = _get_latest_policy(db, ctx.tenant_id)
    if pol is None:
        return {
            "version": 1,
            "allow_external_inference": False,
            "allow_public_chat": False,
            "allowed_classifications": ["public"],
            "allow_exact_math_coefficients": False,
            "allow_abstract_sql_schema": False,
            "retention_days": 365,
        }
    return {
        "version": pol.version,
        "allow_external_inference": pol.allow_external_inference,
        "allow_public_chat": pol.allow_public_chat,
        "allowed_classifications": pol.allowed_classifications,
        "allow_exact_math_coefficients": pol.allow_exact_math_coefficients,
        "allow_abstract_sql_schema": pol.allow_abstract_sql_schema,
        "retention_days": pol.retention_days,
        "updated_by": pol.updated_by,
        "created_at": pol.created_at.isoformat(),
    }


@router.put("/privacy/policy")
def update_privacy_policy(
    body: PrivacyPolicyUpdateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_MANAGE)
    # Lock workspace row to prevent concurrent max(version)+1 collisions
    db.execute(select(Workspace.id).where(Workspace.id == ctx.tenant_id).with_for_update())
    latest = _get_latest_policy(db, ctx.tenant_id)
    next_ver = (latest.version + 1) if latest is not None else 1
    pol = PrivacyPolicy(
        tenant_id=ctx.tenant_id,
        version=next_ver,
        allow_external_inference=body.allow_external_inference,
        allow_public_chat=body.allow_public_chat,
        allowed_classifications=list(body.allowed_classifications),
        allow_exact_math_coefficients=body.allow_exact_math_coefficients,
        allow_abstract_sql_schema=body.allow_abstract_sql_schema,
        retention_days=body.retention_days,
        updated_by=ctx.principal.user_id,
    )
    db.add(pol)
    db.flush()
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="privacy_policy.updated",
        resource_type="privacy_policy",
        resource_id=str(pol.id),
        correlation_id=ctx.correlation_id,
        metadata={"version": pol.version},
    )
    payload = {
        "version": pol.version,
        "allow_external_inference": pol.allow_external_inference,
        "allow_public_chat": pol.allow_public_chat,
        "allowed_classifications": pol.allowed_classifications,
        "allow_exact_math_coefficients": pol.allow_exact_math_coefficients,
        "allow_abstract_sql_schema": pol.allow_abstract_sql_schema,
        "retention_days": pol.retention_days,
    }
    db.commit()
    return payload


@router.post("/privacy/preview")
def preview_egress_projection(
    body: PrivacyPreviewRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    """Preview EXACTLY what would leave Axiara before external inference."""
    require_permission(ctx.role, Permission.PRIVACY_POLICY_READ)
    pol_row = _get_latest_policy(db, ctx.tenant_id)
    policy = (
        PolicyConfig(
            version=pol_row.version,
            allow_external_inference=pol_row.allow_external_inference,
            allowed_classifications=frozenset(pol_row.allowed_classifications or ["public"]),
            allow_exact_math_coefficients=pol_row.allow_exact_math_coefficients,
            allow_abstract_sql_schema=pol_row.allow_abstract_sql_schema,
            retention_days=pol_row.retention_days,
            allow_public_chat=pol_row.allow_public_chat,
        )
        if pol_row is not None
        else PolicyConfig()
    )

    envelope = None
    try:
        if body.adapter == "algebra" and body.variable and body.predicate_expr:
            envelope = project_math_task(
                task_kind="algebra_repair",
                policy_version=policy.version,
                variable=body.variable,
                parameters=body.parameters,
                predicate_expr=body.predicate_expr,
                domain_constraints=body.domain_constraints,
            )
        elif body.adapter == "sql":
            envelope, _reverse = project_sql_task(
                task_kind="sql_repair",
                policy_version=policy.version,
                real_columns=body.real_columns,
            )
    except ValueError:
        envelope = None

    verdict = evaluate_egress(
        policy=policy,
        classification=body.classification,
        local_only_requested=body.local_only,
        envelope=envelope,
        raw_content_for_scan={
            "predicate": body.predicate_expr or "",
            "domains": body.domain_constraints,
            "columns": body.real_columns,
        },
    )
    return {
        "decision": verdict.decision.value,
        "egress_allowed": verdict.egress_allowed,
        "policy_version": verdict.policy_version,
        "classification": verdict.classification,
        "reason_codes": list(verdict.reason_codes),
        "detector_hits": list(verdict.detector_hits),
        "projected_payload": envelope.model_dump(mode="json") if (envelope and verdict.egress_allowed) else None,
    }


@router.get("/privacy/decisions")
def list_privacy_decisions(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.PRIVACY_POLICY_READ)
    rows = db.execute(
        select(PrivacyDecisionRecord)
        .where(PrivacyDecisionRecord.tenant_id == ctx.tenant_id)
        .order_by(PrivacyDecisionRecord.created_at.desc(), PrivacyDecisionRecord.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    return {
        "decisions": [
            {
                "id": str(r.id),
                "run_id": str(r.run_id) if r.run_id else None,
                "policy_version": r.policy_version,
                "classification": r.classification,
                "decision": r.decision,
                "egress_allowed": r.egress_allowed,
                "reason_codes": r.reason_codes,
                "detector_hits": r.detector_hits,
                "payload_sha256": r.payload_sha256,
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ]
    }


@router.get("/audit-events")
def list_audit_events(
    limit: int = Query(default=200, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.AUDIT_READ)
    rows = db.execute(
        select(AuditEvent)
        .where(AuditEvent.tenant_id == ctx.tenant_id)
        .order_by(AuditEvent.created_at.desc(), AuditEvent.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    return {
        "events": [
            {
                "id": str(e.id),
                "actor_id": e.actor_id,
                "action": e.action,
                "resource_type": e.resource_type,
                "resource_id": e.resource_id,
                "policy_version": e.policy_version,
                "correlation_id": e.correlation_id,
                "safe_metadata": e.safe_metadata,
                "created_at": e.created_at.isoformat(),
            }
            for e in rows
        ]
    }
