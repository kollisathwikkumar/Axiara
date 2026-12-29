"""Tenant-bound idempotency key checking and conflict detection."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.core.errors import ConflictError
from axiara.db.models import Run


def check_idempotency(
    db: Session,
    *,
    tenant_id: UUID,
    idempotency_key: str,
    request_hash: str,
) -> Run | None:
    """Return existing Run if identical request was submitted, or raise 409 on hash mismatch."""
    existing = db.execute(
        select(Run).where(
            Run.tenant_id == tenant_id,
            Run.idempotency_key == idempotency_key,
        )
    ).scalar_one_or_none()
    if existing is None:
        return None
    if existing.request_hash != request_hash:
        raise ConflictError(
            reason_code="IDEMPOTENCY_KEY_CONFLICT",
            message="Idempotency-Key was already used with a different request payload",
        )
    return existing
