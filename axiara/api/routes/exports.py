"""Versioned report export generation route (JSON, Markdown, formula-safe CSV)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.api.schemas import ExportCreateRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import NotFoundError
from axiara.db.models import Artifact, Claim, Contract, Evidence, Run
from axiara.db.session import get_db
from axiara.storage.object_store import LocalObjectStore
from axiara.storage.signed_urls import create_signed_download_token
from axiara.trace.audit import log_audit_event
from axiara.trace.reports import (
    build_report_document,
    render_report_csv,
    render_report_json,
    render_report_markdown,
)

router = APIRouter(prefix="/v1", tags=["exports"])


@router.post("/runs/{run_id}/exports", status_code=status.HTTP_201_CREATED)
def export_run_report(
    run_id: UUID,
    body: ExportCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.EXPORT_CREATE)
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != ctx.tenant_id:
        raise NotFoundError("RUN_NOT_FOUND", "Run not found")
    contract = db.get(Contract, run.contract_id)
    if contract is None or contract.tenant_id != ctx.tenant_id:
        raise NotFoundError("CONTRACT_NOT_FOUND", "Contract not found")

    claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == run.id)).scalars().all()
    evidence = db.execute(select(Evidence).where(Evidence.tenant_id == ctx.tenant_id, Evidence.run_id == run.id)).scalars().all()

    report_doc = build_report_document(
        run_id=str(run.id),
        tenant_id=str(ctx.tenant_id),
        contract_version=contract.version,
        contract_spec_hash=contract.spec_hash,
        adapter=contract.adapter,
        run_state=run.state,
        result_status=run.result_status,
        local_only=run.local_only,
        snapshot_sha256=run.summary_json.get("snapshot_sha256"),
        claims=[
            {
                "id": str(c.id),
                "claim_key": c.claim_key,
                "status": c.status,
                "reason_code": c.reason_code,
                "is_stale": c.is_stale,
                "checker_version": c.checker_version,
                "predicate": c.predicate,
            }
            for c in claims
        ],
        evidence=[
            {
                "id": str(e.id),
                "evidence_kind": e.evidence_kind,
                "content_hash": e.content_hash,
                "manifest_signature": e.manifest_signature,
                "is_stale": e.is_stale,
            }
            for e in evidence
        ],
        signing_secret=settings.signing_secret,
    )

    if body.format == "json":
        raw = render_report_json(report_doc)
        content_type = "application/json"
        suffix = ".json"
    elif body.format == "markdown":
        raw = render_report_markdown(report_doc)
        content_type = "text/markdown; charset=utf-8"
        suffix = ".md"
    else:
        raw = render_report_csv(report_doc)
        content_type = "text/csv; charset=utf-8"
        suffix = ".csv"

    store = LocalObjectStore(settings.object_store_dir)
    stored = store.put_bytes(
        tenant_id=str(ctx.tenant_id),
        category="exports",
        data=raw,
        suffix=suffix,
    )
    art = Artifact(
        tenant_id=ctx.tenant_id,
        artifact_kind=f"report_{body.format}",
        object_ref=stored.object_ref,
        content_hash=stored.sha256,
        content_type=content_type,
        byte_size=stored.byte_size,
        classification=contract.classification,
        origin_kind="production",
    )
    db.add(art)
    db.flush()

    token, expires_at = create_signed_download_token(
        secret=settings.signing_secret,
        tenant_id=ctx.tenant_id,
        artifact_id=art.id,
        content_hash=art.content_hash,
        subject_user_id=ctx.principal.user_id,
        ttl_seconds=300,
    )
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="report.exported",
        resource_type="artifact",
        resource_id=str(art.id),
        correlation_id=ctx.correlation_id,
        metadata={"export_format": body.format, "sha256": art.content_hash},
    )
    payload = {
        "artifact_id": str(art.id),
        "format": body.format,
        "sha256": art.content_hash,
        "manifest_hash": report_doc["content_hash"],
        "manifest_signature": report_doc["manifest_signature"],
        "download_url": f"/v1/artifacts/{art.id}/download?token={token}",
        "expires_at": expires_at,
    }
    db.commit()
    return payload
