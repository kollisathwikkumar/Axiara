"""Source registry, fail-closed ingestion, and snapshot inspection routes."""

from __future__ import annotations

from urllib.parse import urlparse
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from axiara.api.schemas import ApprovalRequest, IngestionRequest, SourceCreateRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.core.errors import ConflictError, NotFoundError, PolicyDeniedError, ValidationError
from axiara.core.types import OriginKind
from axiara.db.models import Snapshot, Source, SourceVersion
from axiara.db.session import get_db
from axiara.ingestion.pipeline import approve_snapshot, ingest_bytes_to_snapshot
from axiara.ingestion.ssrf import validate_egress_url
from axiara.storage.factory import create_object_store
from axiara.trace.audit import log_audit_event
from axiara.trace.lineage import invalidate_downstream

router = APIRouter(prefix="/v1", tags=["sources & snapshots"])


def _enforce_source_endpoint_scope(url: str, allowed_endpoint: str | None) -> None:
    if not allowed_endpoint:
        return
    u = urlparse(url.strip())
    a = urlparse(allowed_endpoint.strip())
    if (u.scheme, u.hostname, u.port) != (a.scheme, a.hostname, a.port):
        raise PolicyDeniedError("SOURCE_ENDPOINT_MISMATCH", "URL does not match source allowed_endpoint origin")
    if a.path and not u.path.startswith(a.path):
        raise PolicyDeniedError("SOURCE_ENDPOINT_MISMATCH", "URL path outside source allowed_endpoint prefix")


@router.post("/sources", status_code=status.HTTP_201_CREATED)
def register_source(
    body: SourceCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.SOURCE_REGISTER)
    if settings.reject_test_origin_artifacts and body.origin_kind == OriginKind.TEST_SYNTHETIC.value:
        raise PolicyDeniedError("TEST_SOURCE_DENIED_IN_PROD", "Production registries reject test_synthetic sources")
    if body.allowed_endpoint:
        validate_egress_url(
            body.allowed_endpoint,
            allowed_hosts=settings.allowed_hosts_list,
            require_https=settings.is_production,
            resolve_dns=False,
        )

    source = Source(
        tenant_id=ctx.tenant_id,
        slug=body.slug,
        name=body.name.strip(),
        connector_id=body.connector_id,
        trust_state=body.trust_state,
        origin_kind=body.origin_kind,
        owner=body.owner,
        license=body.license,
        access_scope=body.access_scope,
        update_cadence=body.update_cadence,
        allowed_endpoint=body.allowed_endpoint,
    )
    db.add(source)
    try:
        db.flush()
    except IntegrityError as exc:
        db.rollback()
        raise ConflictError("SOURCE_SLUG_EXISTS", "Source slug already exists in this workspace") from exc

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="source.registered",
        resource_type="source",
        resource_id=str(source.id),
        correlation_id=ctx.correlation_id,
        metadata={"origin_kind": source.origin_kind, "classification": source.access_scope},
    )
    payload: dict[str, object] = {
        "id": str(source.id),
        "slug": source.slug,
        "name": source.name,
        "connector_id": source.connector_id,
        "trust_state": source.trust_state,
        "origin_kind": source.origin_kind,
        "access_scope": source.access_scope,
    }
    db.commit()
    return payload


@router.get("/sources")
def list_sources(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.SOURCE_READ)
    sources = db.execute(
        select(Source)
        .where(Source.tenant_id == ctx.tenant_id)
        .order_by(Source.created_at.desc(), Source.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    return {
        "sources": [
            {
                "id": str(s.id),
                "slug": s.slug,
                "name": s.name,
                "connector_id": s.connector_id,
                "trust_state": s.trust_state,
                "origin_kind": s.origin_kind,
                "owner": s.owner,
                "license": s.license,
                "access_scope": s.access_scope,
                "created_at": s.created_at.isoformat(),
            }
            for s in sources
        ]
    }


def _fetch_allowlisted_bytes(url: str, settings: Settings, allowed_endpoint: str | None) -> tuple[bytes, bool]:
    current = url
    for _hop in range(3):
        _enforce_source_endpoint_scope(current, allowed_endpoint)
        validate_egress_url(
            current,
            allowed_hosts=settings.allowed_hosts_list,
            require_https=settings.is_production,
            resolve_dns=True,
        )
        try:
            with (
                httpx.Client(
                    timeout=30.0,
                    follow_redirects=False,
                    trust_env=False,
                    headers={"Accept-Encoding": "identity"},
                ) as client,
                client.stream("GET", current) as resp,
            ):
                if resp.status_code in (301, 302, 303, 307, 308):
                    loc = resp.headers.get("location")
                    if not loc:
                        raise PolicyDeniedError("SSRF_REDIRECT_INVALID", "Redirect missing Location header")
                    current = str(resp.url.join(loc))
                    continue
                if resp.status_code != 200:
                    raise ValidationError("SOURCE_FETCH_FAILED", "Remote connector fetch failed")
                chunks: list[bytes] = []
                total = 0
                for chunk in resp.iter_raw():
                    total += len(chunk)
                    if total > settings.max_ingestion_bytes:
                        raise ValidationError("PAYLOAD_TOO_LARGE", "Remote payload exceeds ingestion byte limit")
                    chunks.append(chunk)
                raw = b"".join(chunks)
                ctype = (resp.headers.get("content-type") or "").lower()
                is_gz = (
                    urlparse(current).path.lower().endswith(".gz")
                    or "gzip" in ctype
                    or raw[:2] == b"\x1f\x8b"
                )
                return raw, is_gz
        except (PolicyDeniedError, ValidationError):
            raise
        except httpx.HTTPError as exc:
            raise ValidationError("SOURCE_FETCH_FAILED", f"Remote connector error ({type(exc).__name__})") from exc
    raise PolicyDeniedError("SSRF_TOO_MANY_REDIRECTS", "Exceeded maximum allowed redirects")


@router.post("/sources/{source_id}/ingestions", status_code=status.HTTP_201_CREATED)
def start_ingestion(
    source_id: UUID,
    body: IngestionRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.SOURCE_INGEST)
    source = db.get(Source, source_id)
    if source is None or source.tenant_id != ctx.tenant_id:
        raise NotFoundError("SOURCE_NOT_FOUND", "Source not found")
    if settings.reject_test_origin_artifacts and source.origin_kind == OriginKind.TEST_SYNTHETIC.value:
        raise PolicyDeniedError("TEST_SOURCE_DENIED_IN_PROD", "Cannot ingest into test_synthetic source in production")

    if body.inline_content is not None and body.source_url is not None:
        raise ValidationError("INGESTION_INPUT_AMBIGUOUS", "Provide either inline_content or source_url, not both")

    expected_format = "json" if source.connector_id == "tabular_json" else "csv"
    if body.format_kind != expected_format:
        raise ValidationError(
            "SOURCE_FORMAT_MISMATCH",
            f"Connector '{source.connector_id}' requires format '{expected_format}', got '{body.format_kind}'",
        )

    is_gzipped = False
    if body.inline_content is not None:
        raw_bytes = body.inline_content.encode("utf-8")
    elif body.source_url is not None:
        raw_bytes, is_gzipped = _fetch_allowlisted_bytes(body.source_url, settings, source.allowed_endpoint)
    else:
        raise ValidationError("INGESTION_INPUT_MISSING", "Provide inline_content or an allowlisted source_url")

    store = create_object_store(settings)
    snap = ingest_bytes_to_snapshot(
        db,
        settings=settings,
        store=store,
        tenant_id=ctx.tenant_id,
        source=source,
        raw_bytes=raw_bytes,
        format_kind=body.format_kind,
        is_gzipped=is_gzipped,
        external_ref=body.external_ref,
        observation_start=body.observation_start,
        observation_end=body.observation_end,
        origin_kind=body.origin_kind,
    )
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="snapshot.ingested",
        resource_type="snapshot",
        resource_id=str(snap.id),
        correlation_id=ctx.correlation_id,
        metadata={
            "row_count": snap.row_count,
            "sha256": snap.sha256,
            "approval_state": snap.approval_state,
            "origin_kind": snap.origin_kind,
        },
    )
    payload: dict[str, object] = {
        "id": str(snap.id),
        "source_version_id": str(snap.source_version_id),
        "sha256": snap.sha256,
        "schema_hash": snap.schema_hash,
        "row_count": snap.row_count,
        "approval_state": snap.approval_state,
        "quality_report": snap.quality_report,
        "origin_kind": snap.origin_kind,
    }
    db.commit()
    return payload


@router.get("/sources/{source_id}")
def get_source(
    source_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.SOURCE_READ)
    s = db.get(Source, source_id)
    if s is None or s.tenant_id != ctx.tenant_id:
        raise NotFoundError("SOURCE_NOT_FOUND", "Source not found")
    return {
        "id": str(s.id),
        "slug": s.slug,
        "name": s.name,
        "connector_id": s.connector_id,
        "trust_state": s.trust_state,
        "origin_kind": s.origin_kind,
        "owner": s.owner,
        "license": s.license,
        "access_scope": s.access_scope,
        "update_cadence": s.update_cadence,
        "allowed_endpoint": s.allowed_endpoint,
        "created_at": s.created_at.isoformat(),
    }


@router.get("/sources/{source_id}/snapshots")
def list_source_snapshots(
    source_id: UUID,
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.SOURCE_READ)
    source = db.get(Source, source_id)
    if source is None or source.tenant_id != ctx.tenant_id:
        raise NotFoundError("SOURCE_NOT_FOUND", "Source not found")
    rows = db.execute(
        select(Snapshot, SourceVersion.version)
        .join(SourceVersion, Snapshot.source_version_id == SourceVersion.id)
        .where(Snapshot.tenant_id == ctx.tenant_id, SourceVersion.source_id == source.id)
        .order_by(Snapshot.created_at.desc(), Snapshot.id.desc())
        .offset(offset)
        .limit(limit)
    ).all()
    return {
        "snapshots": [
            {
                "id": str(snap.id),
                "source_version_id": str(snap.source_version_id),
                "source_version": ver,
                "sha256": snap.sha256,
                "schema_hash": snap.schema_hash,
                "row_count": snap.row_count,
                "approval_state": snap.approval_state,
                "approved_by": snap.approved_by,
                "quality_report": snap.quality_report,
                "origin_kind": snap.origin_kind,
                "invalidated": snap.invalidated,
                "created_at": snap.created_at.isoformat(),
            }
            for snap, ver in rows
        ]
    }


@router.get("/snapshots/{snapshot_id}")
def get_snapshot(
    snapshot_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.SOURCE_READ)
    snap = db.get(Snapshot, snapshot_id)
    if snap is None or snap.tenant_id != ctx.tenant_id:
        raise NotFoundError("SNAPSHOT_NOT_FOUND", "Snapshot not found")
    sv = db.get(SourceVersion, snap.source_version_id)
    return {
        "id": str(snap.id),
        "source_version_id": str(snap.source_version_id),
        "source_version": sv.version if sv else None,
        "sha256": snap.sha256,
        "schema_hash": snap.schema_hash,
        "transform_code_hash": snap.transform_code_hash,
        "row_count": snap.row_count,
        "approval_state": snap.approval_state,
        "approved_by": snap.approved_by,
        "quality_report": snap.quality_report,
        "origin_kind": snap.origin_kind,
        "invalidated": snap.invalidated,
        "created_at": snap.created_at.isoformat(),
    }


@router.post("/snapshots/{snapshot_id}/approve")
def approve_snapshot_route(
    snapshot_id: UUID,
    body: ApprovalRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.SNAPSHOT_APPROVE)
    snap = approve_snapshot(
        db,
        snapshot_id=snapshot_id,
        actor_id=ctx.principal.user_id,
        decision=body.decision,
        tenant_id=ctx.tenant_id,
    )
    inv: dict[str, int] = {}
    if body.decision == "rejected":
        snap.invalidated = True
        inv = invalidate_downstream(db, tenant_id=ctx.tenant_id, root_id=snap.id)
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action=f"snapshot.{body.decision}",
        resource_type="snapshot",
        resource_id=str(snap.id),
        correlation_id=ctx.correlation_id,
        metadata={"approval_state": snap.approval_state, **inv},
    )
    payload: dict[str, object] = {
        "id": str(snap.id),
        "approval_state": snap.approval_state,
        "invalidated": snap.invalidated,
        "downstream_invalidated": inv,
    }
    db.commit()
    return payload
