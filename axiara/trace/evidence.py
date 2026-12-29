"""Axiara Trace evidence validator.

Accepts a CheckResult ONLY after verifying:
- referenced Evidence rows exist, belong to the same tenant, run & claim, and are not stale
- scope_ref matches the claim's recorded scope_ref
- claim is not already marked stale
- content_hash integrity matches payload_json (and manifest_signature when signing_secret is provided)
- status obeys adapter-specific truth ceiling (SQL != PROVED_SCOPED, Algebra != TESTED_SNAPSHOT)
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.core.canonical import sha256_canonical
from axiara.core.errors import ValidationError
from axiara.core.types import AdapterKind, CheckResult, VerificationStatus
from axiara.db.models import Claim, Evidence
from axiara.trace.manifests import verify_manifest


def validate_check_result(
    db: Session,
    *,
    tenant_id: UUID,
    adapter: str,
    result: CheckResult,
    signing_secret: str | None = None,
) -> Claim:
    claim = db.get(Claim, result.claim_id)
    if claim is None or claim.tenant_id != tenant_id:
        raise ValidationError("EVIDENCE_CLAIM_NOT_FOUND", "Claim referenced by CheckResult not found")

    if claim.is_stale:
        raise ValidationError("CLAIM_STALE", "Cannot update a claim that has already been invalidated")

    if result.scope_ref != claim.scope_ref:
        raise ValidationError("EVIDENCE_SCOPE_MISMATCH", "CheckResult scope_ref does not match claim scope_ref")

    # Enforce adapter-specific truth ceilings
    if adapter == AdapterKind.SQL.value and result.status == VerificationStatus.PROVED_SCOPED.value:
        raise ValidationError(
            "EVIDENCE_STATUS_OVERCLAIM",
            "Finite SQL snapshot checks cannot be labeled PROVED_SCOPED; use TESTED_SNAPSHOT",
        )
    if adapter == AdapterKind.ALGEBRA.value and result.status == VerificationStatus.TESTED_SNAPSHOT.value:
        raise ValidationError(
            "EVIDENCE_STATUS_OVERCLAIM",
            "Algebra checks cannot be labeled TESTED_SNAPSHOT",
        )

    if result.status in (
        VerificationStatus.PROVED_SCOPED.value,
        VerificationStatus.TESTED_SNAPSHOT.value,
        VerificationStatus.DISPROVED.value,
    ):
        if not result.evidence_refs:
            raise ValidationError(
                "EVIDENCE_REFS_REQUIRED",
                f"Status '{result.status}' requires at least one validated evidence reference",
            )
        ev_rows = db.execute(
            select(Evidence).where(
                Evidence.tenant_id == tenant_id,
                Evidence.id.in_(result.evidence_refs),
            )
        ).scalars().all()
        if len(ev_rows) != len(set(result.evidence_refs)):
            raise ValidationError("EVIDENCE_REF_MISSING", "One or more referenced evidence records do not exist")
        for ev in ev_rows:
            if ev.claim_id != claim.id or ev.run_id != claim.run_id:
                raise ValidationError("EVIDENCE_CLAIM_MISMATCH", "Evidence record belongs to a different claim/run")
            if ev.is_stale:
                raise ValidationError("EVIDENCE_STALE", "Cannot accept a check backed by stale evidence")
            recomputed = sha256_canonical(ev.payload_json)
            if recomputed != ev.content_hash:
                raise ValidationError("EVIDENCE_INTEGRITY_FAILED", "Evidence payload hash mismatch")
            if (
                signing_secret is not None
                and ev.manifest_signature
                and not verify_manifest(signing_secret, ev.payload_json, ev.manifest_signature)
            ):
                raise ValidationError("EVIDENCE_SIGNATURE_INVALID", "Evidence manifest signature mismatch")

    claim.status = result.status
    claim.reason_code = result.reason_code
    claim.checker_version = result.engine_version
    db.flush()
    return claim
