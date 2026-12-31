"""Evidence explorer and authorized signed artifact download routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import NotFoundError, PolicyDeniedError, ValidationError
from axiara.core.types import OriginKind
from axiara.db.models import Artifact, CheckRecord, Claim, Evidence, LineageEdge
from axiara.db.session import get_db
from axiara.storage.factory import create_object_store
from axiara.storage.signed_urls import verify_signed_download_token
from axiara.trace.audit import log_audit_event
from axiara.trace.manifests import verify_manifest_with_keyring

router = APIRouter(prefix="/v1", tags=["evidence"])


def _signature_status(ev: Evidence, settings: Settings) -> str:
    if not ev.manifest_signature:
        return "unsigned_legacy"
    if not settings.enable_manifest_signing:
        return "unverified_verifier_disabled"
    ring = settings.parse_signing_keyring()
    if ev.signing_key_id is not None and ev.signing_key_id not in ring:
        return "unknown_key"
    ok = verify_manifest_with_keyring(
        ring, ev.payload_json, ev.manifest_signature, key_id=ev.signing_key_id
    )
    return "signed_verified" if ok else "invalid"


@router.get("/claims/{claim_id}/evidence")
def get_claim_evidence(
    claim_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.EVIDENCE_READ)
    claim = db.get(Claim, claim_id)
    if claim is None or claim.tenant_id != ctx.tenant_id:
        raise NotFoundError("CLAIM_NOT_FOUND", "Claim not found")

    checks = db.execute(
        select(CheckRecord).where(CheckRecord.tenant_id == ctx.tenant_id, CheckRecord.claim_id == claim.id)
    ).scalars().all()
    evidence = db.execute(
        select(Evidence).where(Evidence.tenant_id == ctx.tenant_id, Evidence.claim_id == claim.id)
    ).scalars().all()
    lineage = db.execute(
        select(LineageEdge).where(
            LineageEdge.tenant_id == ctx.tenant_id,
            (LineageEdge.child_id == claim.id) | (LineageEdge.parent_id == claim.id),
        )
    ).scalars().all()

    return {
        "claim": {
            "id": str(claim.id),
            "run_id": str(claim.run_id),
            "claim_key": claim.claim_key,
            "scope_ref": str(claim.scope_ref),
            "scope_hash": claim.scope_hash,
            "predicate": claim.predicate,
            "canonical_repr": claim.canonical_repr,
            "contract_version": claim.contract_version,
            "checker_version": claim.checker_version,
            "status": claim.status,
            "reason_code": claim.reason_code,
            "is_stale": claim.is_stale,
        },
        "checks": [
            {
                "id": str(chk.id),
                "obligation": chk.obligation,
                "status": chk.status,
                "reason_code": chk.reason_code,
                "checker_version": chk.checker_version,
                "duration_ms": chk.duration_ms,
                "details": chk.details_json,
            }
            for chk in checks
        ],
        "evidence": [
            {
                "id": str(ev.id),
                "evidence_kind": ev.evidence_kind,
                "content_hash": ev.content_hash,
                "manifest_signature": ev.manifest_signature,
                "signing_key_id": ev.signing_key_id,
                "signature_status": _signature_status(ev, settings),
                "is_stale": ev.is_stale,
                "payload": ev.payload_json,
            }
            for ev in evidence
        ],
        "lineage": [
            {
                "parent_id": str(edge.parent_id),
                "parent_kind": edge.parent_kind,
                "child_id": str(edge.child_id),
                "child_kind": edge.child_kind,
                "relation": edge.relation,
            }
            for edge in lineage
        ],
    }


@router.get("/artifacts/{artifact_id}/download")
def download_artifact(
    artifact_id: UUID,
    token: str = Query(min_length=16),
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> Response:
    """Authorized download requiring BOTH workspace membership AND valid short-lived signed token."""
    require_permission(ctx.role, Permission.EVIDENCE_READ)
    dl_ring = settings.parse_signing_keyring()
    expected_sha = verify_signed_download_token(
        secret=settings.signing_secret,
        token=token,
        expected_tenant_id=ctx.tenant_id,
        expected_artifact_id=artifact_id,
        expected_user_id=ctx.principal.user_id,
        keyring=dl_ring,
    )
    art = db.get(Artifact, artifact_id)
    if art is None or art.tenant_id != ctx.tenant_id or art.deleted_at is not None:
        raise NotFoundError("ARTIFACT_NOT_FOUND", "Artifact not found")
    if settings.reject_test_origin_artifacts and art.origin_kind == OriginKind.TEST_SYNTHETIC.value:
        raise PolicyDeniedError("TEST_ARTIFACT_DENIED_IN_PROD", "Test-origin artifact download denied in production")
    if expected_sha != art.content_hash:
        raise ValidationError("ARTIFACT_HASH_MISMATCH", "Download token hash does not match stored artifact metadata")

    store = create_object_store(settings)
    store.assert_tenant_ref(art.object_ref, str(ctx.tenant_id))
    data = store.get_bytes(art.object_ref, expected_sha256=art.content_hash)
    content_type = art.content_type
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="artifact.downloaded",
        resource_type="artifact",
        resource_id=str(artifact_id),
        correlation_id=ctx.correlation_id,
        metadata={"sha256": art.content_hash},
    )
    db.commit()
    return Response(
        content=data,
        media_type=content_type,
        headers={
            "X-Content-Type-Options": "nosniff",
            "Content-Disposition": f'attachment; filename="{artifact_id}"',
            "Cache-Control": "no-store",
        },
    )
