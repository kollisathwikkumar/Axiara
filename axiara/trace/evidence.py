"""Axiara Trace evidence validator.

Accepts a CheckResult ONLY after verifying:
- referenced Evidence rows exist, belong to the same tenant, run & claim, and are not stale
- scope_ref matches the claim's recorded scope_ref
- claim is not already marked stale
- content_hash integrity matches payload_json
- manifest signature & signing_key_id obey explicit `require_signature` policy
  (NEVER skips verification of a present signature when no verifier is supplied!)
- signed payload binding matches tenant/run/claim/scope/contract/input/checker when present/required
- critic_report.complete is True and required obligations are present for PROVED_SCOPED / TESTED_SNAPSHOT
- status obeys adapter-specific truth ceiling (SQL != PROVED_SCOPED, Algebra != TESTED_SNAPSHOT)
"""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.core.canonical import sha256_canonical
from axiara.core.errors import ValidationError
from axiara.core.types import AdapterKind, CheckResult, VerificationStatus
from axiara.db.models import Claim, Evidence
from axiara.trace.manifests import verify_manifest, verify_manifest_with_keyring

_REQUIRED_ALGEBRA_OBLIGATIONS = ("guard_coverage", "lost_solution", "spurious_solution")


def _verify_evidence_signature(
    ev: Evidence,
    *,
    require_signature: bool,
    signing_secret: str | None,
    keyring: dict[str, str] | None,
) -> None:
    if require_signature:
        if not ev.manifest_signature:
            raise ValidationError("EVIDENCE_SIGNATURE_REQUIRED", "Signed evidence is required by policy")
        if keyring is not None and not ev.signing_key_id:
            raise ValidationError("EVIDENCE_KEY_ID_REQUIRED", "Evidence signing_key_id is required in keyring mode")

    if not ev.manifest_signature:
        return

    if keyring is None and signing_secret is None:
        raise ValidationError(
            "EVIDENCE_VERIFIER_MISSING",
            "Evidence carries a signature but no verification keyring or secret was supplied",
        )

    if keyring is not None:
        if ev.signing_key_id is None or ev.signing_key_id not in keyring:
            raise ValidationError("EVIDENCE_UNKNOWN_KEY_ID", "Evidence signing_key_id is unknown or missing")
        if not verify_manifest_with_keyring(
            keyring,
            ev.payload_json,
            ev.manifest_signature,
            key_id=ev.signing_key_id,
        ):
            raise ValidationError("EVIDENCE_SIGNATURE_INVALID", "Evidence manifest signature mismatch")
    elif signing_secret is not None and not verify_manifest(
        signing_secret, ev.payload_json, ev.manifest_signature
    ):
        raise ValidationError("EVIDENCE_SIGNATURE_INVALID", "Evidence manifest signature mismatch")


def _verify_evidence_binding(
    ev: Evidence,
    *,
    tenant_id: UUID,
    claim: Claim,
    result: CheckResult,
    expected_binding: dict[str, Any] | None,
) -> None:
    binding = ev.payload_json.get("binding")
    if expected_binding is not None and not isinstance(binding, dict):
        raise ValidationError("EVIDENCE_BINDING_MISSING", "Evidence payload is missing required context binding")
    if not isinstance(binding, dict):
        return

    checks: dict[str, str] = {
        "tenant_id": str(tenant_id),
        "run_id": str(claim.run_id),
        "claim_id": str(claim.id),
        "scope_ref": str(result.scope_ref),
        "scope_hash": str(claim.scope_hash),
        "checker_version": str(result.engine_version),
    }
    if expected_binding is not None:
        for k, v in expected_binding.items():
            checks[k] = str(v)

    for key, expected_val in checks.items():
        actual_val = binding.get(key)
        if actual_val is None or str(actual_val) != expected_val:
            raise ValidationError(
                "EVIDENCE_BINDING_MISMATCH",
                f"Evidence context binding mismatch for '{key}'",
            )


def _verify_critic_and_obligations(
    ev: Evidence,
    *,
    adapter: str,
    status: str,
) -> None:
    if status not in (
        VerificationStatus.PROVED_SCOPED.value,
        VerificationStatus.TESTED_SNAPSHOT.value,
    ):
        return

    critic = ev.payload_json.get("critic_report")
    if not isinstance(critic, dict):
        raise ValidationError(
            "EVIDENCE_OBLIGATIONS_INCOMPLETE",
            f"Status '{status}' requires a complete deterministic critic_report",
        )
    if (
        critic.get("complete") is not True
        or bool(critic.get("failed_obligations"))
        or bool(critic.get("unchecked_obligations"))
    ):
        raise ValidationError(
            "EVIDENCE_OBLIGATIONS_INCOMPLETE",
            f"Status '{status}' rejected because critic_report is incomplete or has failed/unchecked obligations",
        )

    if adapter == AdapterKind.ALGEBRA.value:
        obls = ev.payload_json.get("obligations")
        if not isinstance(obls, list):
            raise ValidationError("EVIDENCE_OBLIGATIONS_INCOMPLETE", "Algebra evidence missing obligations list")
        by_name = {
            str(o.get("obligation")): o
            for o in obls
            if isinstance(o, dict) and o.get("obligation")
        }
        for req in _REQUIRED_ALGEBRA_OBLIGATIONS:
            entry = by_name.get(req)
            if entry is None or entry.get("status") != VerificationStatus.PROVED_SCOPED.value:
                raise ValidationError(
                    "EVIDENCE_OBLIGATIONS_INCOMPLETE",
                    f"Required algebra obligation '{req}' is missing or not PROVED_SCOPED",
                )


def validate_check_result(
    db: Session,
    *,
    tenant_id: UUID,
    adapter: str,
    result: CheckResult,
    signing_secret: str | None = None,
    keyring: dict[str, str] | None = None,
    require_signature: bool = False,
    expected_binding: dict[str, Any] | None = None,
    require_critic_gate: bool = True,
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
            _verify_evidence_signature(
                ev,
                require_signature=require_signature,
                signing_secret=signing_secret,
                keyring=keyring,
            )
            _verify_evidence_binding(
                ev,
                tenant_id=tenant_id,
                claim=claim,
                result=result,
                expected_binding=expected_binding,
            )
            if require_critic_gate:
                _verify_critic_and_obligations(ev, adapter=adapter, status=result.status)

    claim.status = result.status
    claim.reason_code = result.reason_code
    claim.checker_version = result.engine_version
    db.flush()
    return claim
