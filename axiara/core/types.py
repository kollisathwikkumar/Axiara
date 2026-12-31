"""Strict Pydantic boundary schemas and canonical enums for Axiara."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field


class StrictModel(BaseModel):
    """Base schema rejecting unknown fields and implicit type coercion."""

    model_config = ConfigDict(extra="forbid", strict=True)


def _strict_uuid_parse(value: Any) -> UUID:
    if isinstance(value, UUID):
        return value
    if isinstance(value, str):
        return UUID(value)
    raise ValueError("UUID must be a valid UUID string")


StrictUUID = Annotated[UUID, BeforeValidator(_strict_uuid_parse)]


class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    REVIEWER = "reviewer"
    ANALYST = "analyst"
    VIEWER = "viewer"


class AdapterKind(StrEnum):
    ALGEBRA = "algebra"
    SQL = "sql"


class VerificationStatus(StrEnum):
    """Exact verification states permitted by Axiara Trace (no fabricated truth)."""

    PROVED_SCOPED = "PROVED_SCOPED"
    TESTED_SNAPSHOT = "TESTED_SNAPSHOT"
    DISPROVED = "DISPROVED"
    UNKNOWN = "UNKNOWN"
    REJECTED = "REJECTED"


class RunState(StrEnum):
    """Durable execution state machine (separate from VerificationStatus!)."""

    QUEUED = "QUEUED"
    VALIDATING = "VALIDATING"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    RUNNING = "RUNNING"
    VERIFYING = "VERIFYING"
    COMPLETED = "COMPLETED"
    REJECTED = "REJECTED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class TaskStatus(StrEnum):
    PENDING = "PENDING"
    LEASED = "LEASED"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"


class DataClassification(StrEnum):
    PUBLIC = "public"
    INTERNAL = "internal"
    CONFIDENTIAL = "confidential"
    RESTRICTED = "restricted"
    UNCLASSIFIED = "unclassified"


class PrivacyDecision(StrEnum):
    ALLOWED = "ALLOWED"
    DENIED = "DENIED"
    LOCAL_ONLY = "LOCAL_ONLY"
    REVIEW_REQUIRED = "REVIEW_REQUIRED"


class TrustState(StrEnum):
    PENDING = "pending"
    AUTHORITATIVE = "authoritative"
    NON_AUTHORITATIVE = "non_authoritative"
    CONFLICTING = "conflicting"
    REVOKED = "revoked"


class OriginKind(StrEnum):
    PRODUCTION = "production"
    TEST_SYNTHETIC = "test_synthetic"


class CheckResult(StrictModel):
    """Boundary contract returned by Axiara Verify workers and validated by Axiara Trace."""

    claim_id: UUID
    status: Literal["PROVED_SCOPED", "TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"]
    evidence_refs: list[UUID]
    scope_ref: UUID
    engine_version: str = Field(min_length=1, max_length=128)
    reason_code: str = Field(min_length=1, max_length=128)


class WitnessPayload(StrictModel):
    """A reproducible witness (formal counterexample or observed row mismatch)."""

    witness_kind: Literal["formal_counterexample", "snapshot_row_mismatch", "boundary_case"]
    failed_obligation: str = Field(min_length=1, max_length=128)
    assignment: dict[str, Any]
    expected_value: Any = None
    actual_value: Any = None
    rechecked_independently: bool = False
    note: str = ""


class Principal(BaseModel):
    """Authenticated caller identity extracted from verified token."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    user_id: str = Field(min_length=1, max_length=256)
    email: str | None = None
    display_name: str | None = None
    auth_method: Literal["oidc_jwks", "dev_jwt", "service_assertion"] = "oidc_jwks"
    issued_at: datetime | None = None
    auth_time: datetime | None = None
