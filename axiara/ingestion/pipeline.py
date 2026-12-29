"""Ingestion pipeline service: Quarantine -> Validate -> Approve -> Immutable Snapshot."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from axiara.config import Settings
from axiara.core.canonical import sha256_bytes, sha256_canonical
from axiara.core.errors import NotFoundError, PolicyDeniedError, ValidationError
from axiara.core.types import OriginKind
from axiara.db.models import Artifact, LineageEdge, Snapshot, Source, SourceVersion
from axiara.ingestion.connectors import APPROVED_CONNECTORS, normalize_ghcn_rows
from axiara.ingestion.quarantine import (
    parse_csv_strict,
    parse_json_records_strict,
    safe_decompress_gzip,
)
from axiara.ingestion.validator import validate_dataset_quality
from axiara.storage.object_store import LocalObjectStore

TRANSFORM_CODE_HASH = sha256_bytes(b"axiara-ingestion-transform-v1")


def ingest_bytes_to_snapshot(
    db: Session,
    *,
    settings: Settings,
    store: LocalObjectStore,
    tenant_id: UUID,
    source: Source,
    raw_bytes: bytes,
    format_kind: str = "csv",
    is_gzipped: bool = False,
    external_ref: str = "",
    observation_start: str | None = None,
    observation_end: str | None = None,
    origin_kind: str = OriginKind.PRODUCTION.value,
) -> Snapshot:
    """Quarantine raw bytes, parse strictly, validate quality, and record immutable Snapshot."""
    if source.connector_id not in APPROVED_CONNECTORS:
        raise PolicyDeniedError("UNAPPROVED_CONNECTOR", f"Connector '{source.connector_id}' is not approved")
    if settings.reject_test_origin_artifacts and origin_kind == OriginKind.TEST_SYNTHETIC.value:
        raise PolicyDeniedError(
            "TEST_ARTIFACT_DENIED_IN_PROD",
            "Production registries reject test_synthetic artifacts",
        )
    if len(raw_bytes) > settings.max_ingestion_bytes:
        raise ValidationError("PAYLOAD_TOO_LARGE", "Ingestion payload exceeds configured byte limit")

    # 1. Quarantine original raw bytes immutably
    raw_stored = store.put_bytes(
        tenant_id=str(tenant_id),
        category="quarantine",
        data=raw_bytes,
        suffix=".gz" if is_gzipped else f".{format_kind}",
    )
    raw_artifact = Artifact(
        tenant_id=tenant_id,
        artifact_kind="raw_ingestion",
        object_ref=raw_stored.object_ref,
        content_hash=raw_stored.sha256,
        content_type="application/gzip" if is_gzipped else ("text/csv" if format_kind == "csv" else "application/json"),
        byte_size=raw_stored.byte_size,
        classification=source.access_scope,
        origin_kind=origin_kind,
    )
    db.add(raw_artifact)
    db.flush()

    # 2. Safe decompression + strict parsing
    uncompressed = safe_decompress_gzip(raw_bytes, max_bytes=settings.max_ingestion_bytes) if is_gzipped else raw_bytes
    if format_kind == "csv":
        parsed = parse_csv_strict(uncompressed, max_bytes=settings.max_ingestion_bytes)
    elif format_kind == "json":
        parsed = parse_json_records_strict(uncompressed, max_bytes=settings.max_ingestion_bytes)
    else:
        raise ValidationError("UNSUPPORTED_FORMAT", f"Format '{format_kind}' is unsupported")

    # 3. Connector-specific normalization (never imputes missing values!)
    connector = APPROVED_CONNECTORS[source.connector_id]
    rows = normalize_ghcn_rows(parsed.rows) if source.connector_id == "noaa_ghcn_daily" else parsed.rows
    columns = (
        [c["name"] for c in connector.default_columns]
        if connector.default_columns
        else parsed.columns
    )
    schema_hash = sha256_canonical({"columns": columns, "connector": source.connector_id})

    # 4. Data quality validation
    quality = validate_dataset_quality(
        rows,
        required_fields=connector.required_fields,
        numeric_ranges=connector.numeric_ranges,
        unique_keys=connector.unique_keys or None,
        qflag_field="qflag" if source.connector_id == "noaa_ghcn_daily" else None,
        accepted_qflags={""} if source.connector_id == "noaa_ghcn_daily" else None,
        schema_hash=schema_hash,
    )

    # 5. Store canonical normalized snapshot payload & quality report immutably
    canonical_payload = json.dumps({"columns": columns, "rows": rows}, separators=(",", ":"), sort_keys=True).encode("utf-8")
    snap_stored = store.put_bytes(
        tenant_id=str(tenant_id),
        category="snapshots",
        data=canonical_payload,
        suffix=".json",
    )
    quality_bytes = json.dumps(quality.__dict__, separators=(",", ":"), sort_keys=True).encode("utf-8")
    q_stored = store.put_bytes(
        tenant_id=str(tenant_id),
        category="quality_reports",
        data=quality_bytes,
        suffix=".json",
    )
    q_artifact = Artifact(
        tenant_id=tenant_id,
        artifact_kind="quality_report",
        object_ref=q_stored.object_ref,
        content_hash=q_stored.sha256,
        content_type="application/json",
        byte_size=q_stored.byte_size,
        classification=source.access_scope,
        origin_kind=origin_kind,
    )
    db.add(q_artifact)
    db.flush()

    # 6. Create next SourceVersion + Snapshot (needs_review if anomalies/conflicts detected!)
    # Lock source row before computing next SourceVersion.version to prevent races
    db.execute(select(Source.id).where(Source.id == source.id, Source.tenant_id == tenant_id).with_for_update())
    max_ver = db.execute(
        select(func.coalesce(func.max(SourceVersion.version), 0)).where(SourceVersion.source_id == source.id)
    ).scalar_one()
    sv = SourceVersion(
        tenant_id=tenant_id,
        source_id=source.id,
        version=int(max_ver) + 1,
        external_ref=external_ref,
        observation_start=observation_start,
        observation_end=observation_end,
        metadata_json={"format": format_kind, "origin_kind": origin_kind, "columns": columns},
    )
    db.add(sv)
    db.flush()

    approval_state = "quarantined" if quality.passed_strict_checks else "needs_review"
    snapshot = Snapshot(
        tenant_id=tenant_id,
        source_version_id=sv.id,
        raw_artifact_id=raw_artifact.id,
        object_ref=snap_stored.object_ref,
        sha256=snap_stored.sha256,
        schema_hash=schema_hash,
        transform_code_hash=TRANSFORM_CODE_HASH,
        quality_ref=q_artifact.id,
        quality_report=quality.__dict__,
        row_count=quality.row_count,
        approval_state=approval_state,
        authorization_scope=source.access_scope,
        origin_kind=origin_kind,
    )
    db.add(snapshot)
    db.flush()

    # Lineage: raw_artifact -> snapshot
    db.add(
        LineageEdge(
            tenant_id=tenant_id,
            parent_id=raw_artifact.id,
            parent_kind="raw_artifact",
            child_id=snapshot.id,
            child_kind="snapshot",
            relation="ingested_from",
        )
    )
    db.flush()
    return snapshot


def approve_snapshot(
    db: Session,
    *,
    snapshot_id: UUID,
    actor_id: str,
    decision: str,
    tenant_id: UUID | None = None,
) -> Snapshot:
    snap = db.get(Snapshot, snapshot_id)
    if snap is None or (tenant_id is not None and snap.tenant_id != tenant_id):
        raise NotFoundError("SNAPSHOT_NOT_FOUND", "Snapshot not found")
    if decision not in ("approved", "rejected"):
        raise ValidationError("INVALID_DECISION", "Decision must be 'approved' or 'rejected'")
    if decision == "approved" and (snap.invalidated or snap.approval_state in ("rejected", "superseded")):
        raise ValidationError("SNAPSHOT_INVALID_TRANSITION", "Cannot approve a rejected, superseded, or invalidated snapshot")
    snap.approval_state = decision
    snap.approved_by = actor_id
    snap.approved_at = datetime.now(UTC)
    db.flush()
    return snap
