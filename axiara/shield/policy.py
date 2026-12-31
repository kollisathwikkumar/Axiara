"""Axiara Shield policy evaluation engine (default-deny for external inference)."""

from __future__ import annotations

from dataclasses import dataclass

from axiara.core.canonical import canonical_json_bytes, sha256_canonical
from axiara.core.types import DataClassification, PrivacyDecision
from axiara.shield.classifier import scan_structure
from axiara.shield.projection import (
    ApprovedEgressEnvelope,
    MathPublicProjection,
    PublicChatEnvelope,
    SqlAbstractProjection,
)


@dataclass(frozen=True)
class PolicyConfig:
    version: int = 1
    allow_external_inference: bool = False
    allowed_classifications: frozenset[str] = frozenset({"public"})
    allow_exact_math_coefficients: bool = False
    allow_abstract_sql_schema: bool = False
    retention_days: int = 365
    allow_public_chat: bool = False


@dataclass(frozen=True)
class ShieldVerdict:
    decision: PrivacyDecision
    egress_allowed: bool
    policy_version: int
    classification: str
    reason_codes: tuple[str, ...]
    detector_hits: tuple[str, ...]
    payload_sha256: str | None


def evaluate_egress(
    *,
    policy: PolicyConfig,
    classification: str | DataClassification,
    local_only_requested: bool,
    envelope: ApprovedEgressEnvelope | PublicChatEnvelope | None,
    raw_content_for_scan: object = None,
) -> ShieldVerdict:
    """Evaluate whether a projected envelope may leave Axiara's boundary.

    Fails closed on: local_only mode, policy disabled, unclassified/private data,
    missing envelope, secret/PII/internal-URL/injection hits, or policy version mismatch.
    """
    cls_str = classification.value if isinstance(classification, DataClassification) else str(classification)
    reasons: list[str] = []
    detector_hits: list[str] = []

    if local_only_requested:
        return ShieldVerdict(
            decision=PrivacyDecision.LOCAL_ONLY,
            egress_allowed=False,
            policy_version=policy.version,
            classification=cls_str,
            reason_codes=("LOCAL_ONLY_REQUESTED",),
            detector_hits=(),
            payload_sha256=None,
        )

    if not policy.allow_external_inference:
        reasons.append("EXTERNAL_INFERENCE_DISABLED")

    if cls_str not in policy.allowed_classifications or cls_str in (
        DataClassification.UNCLASSIFIED.value,
        DataClassification.CONFIDENTIAL.value,
        DataClassification.RESTRICTED.value,
    ):
        reasons.append("CLASSIFICATION_DENIED")

    if envelope is None:
        reasons.append("MISSING_APPROVED_ENVELOPE")
    elif isinstance(envelope, PublicChatEnvelope):
        if envelope.policy_version != policy.version:
            reasons.append("POLICY_VERSION_MISMATCH")
        if not policy.allow_public_chat or cls_str != DataClassification.PUBLIC.value:
            reasons.append("PUBLIC_CHAT_DENIED")
        # Match the provider gateway's bounded envelope size.
        if len(canonical_json_bytes(envelope.model_dump(mode="json"))) > 16_384:
            reasons.append("CHAT_SIZE_LIMIT")
    else:
        if envelope.policy_version != policy.version:
            reasons.append("POLICY_VERSION_MISMATCH")
        if isinstance(envelope.payload, MathPublicProjection) and not policy.allow_exact_math_coefficients:
            reasons.append("EXACT_MATH_COEFFICIENTS_DENIED")
        if isinstance(envelope.payload, SqlAbstractProjection) and not policy.allow_abstract_sql_schema:
            reasons.append("ABSTRACT_SQL_SCHEMA_DENIED")

    if raw_content_for_scan is not None:
        raw_scan = scan_structure(raw_content_for_scan)
        detector_hits.extend(raw_scan.hits)
        if not raw_scan.is_clean_for_egress:
            reasons.append("SENSITIVE_CONTENT_DETECTED")

    payload_sha: str | None = None
    if envelope is not None:
        env_scan = scan_structure(envelope.model_dump(mode="json"))
        detector_hits.extend(env_scan.hits)
        if not env_scan.is_clean_for_egress:
            reasons.append("ENVELOPE_SCAN_FAILED")
        payload_sha = sha256_canonical(envelope.model_dump(mode="json"))

    unique_hits = tuple(sorted(set(detector_hits)))
    unique_reasons = tuple(sorted(set(reasons)))

    if unique_reasons:
        # Prompt injection / secrets / classification denials never auto-fallback to another provider
        decision = (
            PrivacyDecision.REVIEW_REQUIRED
            if "CLASSIFICATION_DENIED" in unique_reasons and len(unique_reasons) == 1
            else PrivacyDecision.DENIED
        )
        return ShieldVerdict(
            decision=decision,
            egress_allowed=False,
            policy_version=policy.version,
            classification=cls_str,
            reason_codes=unique_reasons,
            detector_hits=unique_hits,
            payload_sha256=payload_sha,
        )

    return ShieldVerdict(
        decision=PrivacyDecision.ALLOWED,
        egress_allowed=True,
        policy_version=policy.version,
        classification=cls_str,
        reason_codes=("APPROVED_PUBLIC_CHAT",) if isinstance(envelope, PublicChatEnvelope) else ("APPROVED_PROJECTION",),
        detector_hits=unique_hits,
        payload_sha256=payload_sha,
    )
