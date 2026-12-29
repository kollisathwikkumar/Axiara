"""Payload-free privacy decision persistence for Axiara Shield."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.orm import Session

from axiara.db.models import PrivacyDecisionRecord
from axiara.shield.policy import ShieldVerdict


def record_privacy_decision(
    db: Session,
    *,
    tenant_id: UUID,
    verdict: ShieldVerdict,
    run_id: UUID | None = None,
) -> PrivacyDecisionRecord:
    """Persist ONLY safe metadata (never raw payloads, prompts, secrets, or identifiers)."""
    rec = PrivacyDecisionRecord(
        tenant_id=tenant_id,
        run_id=run_id,
        policy_version=verdict.policy_version,
        classification=verdict.classification,
        decision=verdict.decision.value,
        reason_codes=list(verdict.reason_codes),
        payload_sha256=verdict.payload_sha256,
        egress_allowed=verdict.egress_allowed,
        detector_hits=list(verdict.detector_hits),
    )
    db.add(rec)
    db.flush()
    return rec
