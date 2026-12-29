"""Redacted audit event logger for Axiara Trace.

NEVER stores raw prompts, secrets, API keys, raw dataset rows, or private artifacts.
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.orm import Session

from axiara.db.models import AuditEvent
from axiara.shield.classifier import scan_text

_ALLOWED_METADATA_KEYS = frozenset(
    {
        "adapter",
        "approval_state",
        "classification",
        "decision",
        "engine_version",
        "export_format",
        "local_only",
        "origin_kind",
        "reason_code",
        "result_status",
        "role",
        "row_count",
        "sha256",
        "state",
        "version",
        "claims_invalidated",
        "evidence_invalidated",
    }
)


def log_audit_event(
    db: Session,
    *,
    tenant_id: UUID,
    actor_id: str,
    action: str,
    resource_type: str,
    resource_id: str,
    correlation_id: str | None = None,
    metadata: dict[str, Any] | None = None,
    policy_version: str = "v1",
) -> AuditEvent:
    """Record an audit event with positive allowlist metadata filtering."""
    safe_meta: dict[str, Any] = {}
    if metadata:
        for k, v in metadata.items():
            if k not in _ALLOWED_METADATA_KEYS:
                continue
            if isinstance(v, str) and not scan_text(v).is_clean_for_egress:
                safe_meta[k] = "[REDACTED]"
            elif isinstance(v, (bool, int, float, str)) or v is None:
                safe_meta[k] = v
    evt = AuditEvent(
        tenant_id=tenant_id,
        actor_id=actor_id,
        action=action,
        resource_type=resource_type,
        resource_id=str(resource_id),
        policy_version=policy_version,
        correlation_id=correlation_id,
        safe_metadata=safe_meta,
    )
    db.add(evt)
    db.flush()
    return evt
