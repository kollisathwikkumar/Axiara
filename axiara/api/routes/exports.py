"""Versioned report export generation route (JSON, Markdown, formula-safe CSV)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.api.schemas import ExportCreateRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import NotFoundError
from axiara.db.models import Artifact, Claim, Contract, Evidence, LineageEdge, Run, Snapshot
from axiara.db.session import get_db
from axiara.storage.factory import create_object_store
from axiara.storage.signed_urls import create_signed_download_token
from axiara.trace.audit import log_audit_event
from axiara.trace.lineage import add_lineage_edge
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

    signing_secret: str | None = None
    signing_key_id: str | None = None
    if settings.enable_manifest_signing:
        ring = settings.parse_signing_keyring()
        signing_key_id = settings.signing_active_kid or next(iter(ring))
        if signing_key_id not in ring:
            signing_key_id = next(iter(ring))
        signing_secret = ring[signing_key_id]

    report_doc = build_report_document(
        run_id=str(run.id),
        tenant_id=str(ctx.tenant_id),
        contract_id=str(contract.id),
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
                "signing_key_id": e.signing_key_id,
                "is_stale": e.is_stale,
            }
            for e in evidence
        ],
        signing_secret=signing_secret,
        signing_key_id=signing_key_id,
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

    store = create_object_store(settings)
    stored = store.put_bytes(
        tenant_id=str(ctx.tenant_id),
        category="exports",
        data=raw,
        suffix=suffix,
    )
    export_origin = "production"
    if contract.adapter == "sql":
        snap_id_raw = (contract.canonical_spec or {}).get("snapshot_id")
        if snap_id_raw:
            try:
                snap = db.get(Snapshot, UUID(str(snap_id_raw)))
                if snap is not None and snap.tenant_id == ctx.tenant_id:
                    export_origin = snap.origin_kind
            except ValueError:
                pass

    art = Artifact(
        tenant_id=ctx.tenant_id,
        artifact_kind=f"report_{body.format}",
        object_ref=stored.object_ref,
        content_hash=stored.sha256,
        content_type=content_type,
        byte_size=stored.byte_size,
        classification=contract.classification,
        origin_kind=export_origin,
    )
    db.add(art)
    db.flush()
    add_lineage_edge(
        db,
        tenant_id=ctx.tenant_id,
        parent_id=run.id,
        parent_kind="run",
        child_id=art.id,
        child_kind="report",
        relation="exported_as",
    )

    dl_ring = settings.parse_signing_keyring()
    dl_kid = settings.signing_active_kid if settings.signing_active_kid in dl_ring else next(iter(dl_ring))
    token, expires_at = create_signed_download_token(
        secret=dl_ring[dl_kid],
        tenant_id=ctx.tenant_id,
        artifact_id=art.id,
        content_hash=art.content_hash,
        subject_user_id=ctx.principal.user_id,
        ttl_seconds=300,
        key_id=dl_kid,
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
        "signing_key_id": report_doc["signing_key_id"],
        "download_url": f"/v1/artifacts/{art.id}/download?token={token}",
        "expires_at": expires_at,
    }
    db.commit()
    return payload


@router.get("/runs/{run_id}/exports")
def list_run_exports(
    run_id: UUID,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    """List prior versioned report exports linked to this run with fresh short-lived download tokens."""
    require_permission(ctx.role, Permission.EVIDENCE_READ)
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != ctx.tenant_id:
        raise NotFoundError("RUN_NOT_FOUND", "Run not found")
    rows = (
        db.execute(
            select(Artifact)
            .join(LineageEdge, LineageEdge.child_id == Artifact.id)
            .where(
                LineageEdge.tenant_id == ctx.tenant_id,
                LineageEdge.parent_id == run.id,
                LineageEdge.child_kind == "report",
                Artifact.tenant_id == ctx.tenant_id,
                Artifact.deleted_at.is_(None),
            )
            .order_by(Artifact.created_at.desc(), Artifact.id.desc())
            .offset(offset)
            .limit(limit)
        )
        .scalars()
        .all()
    )
    dl_ring = settings.parse_signing_keyring()
    dl_kid = settings.signing_active_kid if settings.signing_active_kid in dl_ring else next(iter(dl_ring))
    out: list[dict[str, object]] = []
    for art in rows:
        fmt = art.artifact_kind.removeprefix("report_")
        token, expires_at = create_signed_download_token(
            secret=dl_ring[dl_kid],
            tenant_id=ctx.tenant_id,
            artifact_id=art.id,
            content_hash=art.content_hash,
            subject_user_id=ctx.principal.user_id,
            ttl_seconds=300,
            key_id=dl_kid,
        )
        out.append(
            {
                "artifact_id": str(art.id),
                "format": fmt,
                "sha256": art.content_hash,
                "byte_size": art.byte_size,
                "created_at": art.created_at.isoformat(),
                "download_url": f"/v1/artifacts/{art.id}/download?token={token}",
                "expires_at": expires_at,
            }
        )
    return {"exports": out}
