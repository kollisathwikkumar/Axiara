"""Strict API request and response schemas."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from axiara.core.types import StrictModel, StrictUUID


class DevTokenRequest(StrictModel):
    user_id: str = Field(min_length=1, max_length=128)
    email: str | None = Field(default=None, max_length=256)
    display_name: str | None = Field(default=None, max_length=128)


class WorkspaceCreateRequest(StrictModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]{1,62}[a-z0-9]$")
    name: str = Field(min_length=1, max_length=200)


class MembershipCreateRequest(StrictModel):
    user_id: str = Field(min_length=1, max_length=256)
    role: Literal["admin", "reviewer", "analyst", "viewer"]
    email: str | None = Field(default=None, max_length=320)


class OwnerTransferRequest(StrictModel):
    new_owner_user_id: str = Field(min_length=1, max_length=256)
    confirm_slug: str = Field(min_length=1, max_length=128)
    keep_previous_owner_role: Literal["admin", "reviewer", "analyst", "viewer"] = "admin"


class WorkspaceSettingsPatchRequest(StrictModel):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    llm_model: str | None = Field(default=None, min_length=1, max_length=64)


class PrivacyPolicyUpdateRequest(StrictModel):
    allow_external_inference: bool = False
    allow_public_chat: bool = False
    allowed_classifications: list[Literal["public", "internal"]] = Field(default=["public"])
    allow_exact_math_coefficients: bool = False
    allow_abstract_sql_schema: bool = False
    retention_days: int = Field(default=365, ge=1, le=3650)


class PrivacyPreviewRequest(StrictModel):
    adapter: Literal["algebra", "sql"]
    classification: Literal["public", "internal", "confidential", "restricted", "unclassified"] = "unclassified"
    local_only: bool = False
    variable: str | None = None
    parameters: list[str] = Field(default_factory=list)
    predicate_expr: str | None = None
    domain_constraints: list[str] = Field(default_factory=list)
    real_columns: list[dict[str, Any]] = Field(default_factory=list)


class SourceCreateRequest(StrictModel):
    slug: str = Field(pattern=r"^[a-z0-9][a-z0-9\-]{1,62}[a-z0-9]$")
    name: str = Field(min_length=1, max_length=256)
    connector_id: Literal["noaa_ghcn_daily", "tabular_csv", "tabular_json"]
    owner: str = Field(min_length=1, max_length=256)
    license: str = Field(min_length=1, max_length=256)
    access_scope: Literal["public", "internal", "confidential", "restricted"] = "internal"
    update_cadence: str = Field(default="manual", max_length=64)
    allowed_endpoint: str | None = Field(default=None, max_length=1024)
    trust_state: Literal["pending", "authoritative", "non_authoritative"] = "pending"
    origin_kind: Literal["production", "test_synthetic"] = "production"


class IngestionRequest(StrictModel):
    format_kind: Literal["csv", "json"] = "csv"
    inline_content: str | None = Field(default=None, max_length=10_000_000)
    source_url: str | None = Field(default=None, max_length=1024)
    external_ref: str = Field(default="", max_length=256)
    observation_start: str | None = Field(default=None, max_length=64)
    observation_end: str | None = Field(default=None, max_length=64)
    origin_kind: Literal["production", "test_synthetic"] = "production"


class ApprovalRequest(StrictModel):
    decision: Literal["approved", "rejected"] = "approved"


class ContractCreateRequest(StrictModel):
    title: str = Field(min_length=1, max_length=256)
    adapter: Literal["algebra", "sql"]
    spec: dict[str, Any]
    classification: Literal["public", "internal", "confidential", "restricted", "unclassified"] = "unclassified"
    parent_id: StrictUUID | None = None


class RunCreateRequest(StrictModel):
    contract_id: StrictUUID
    local_only: bool = True
    execute_sync: bool = True
    max_repair_cycles: int = Field(default=2, ge=0, le=5)


class RevisionCreateRequest(StrictModel):
    title: str | None = Field(default=None, max_length=256)
    change_summary: str | None = Field(default=None, max_length=512)
    revised_spec: dict[str, Any]
    local_only: bool = True
    execute_sync: bool = True
    approve_revision: bool = False


class ExportCreateRequest(StrictModel):
    format: Literal["json", "markdown", "csv"] = "json"


class ErrorResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason_code: str
    message: str
    correlation_id: str | None = None
    details: dict[str, Any] = Field(default_factory=dict)


class RunSummaryResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    contract_id: StrictUUID
    parent_run_id: UUID | None
    state: str
    result_status: str
    local_only: bool
    blocking_reason: str | None
    repair_cycles_used: int
    summary: dict[str, Any]
    created_at: datetime
    updated_at: datetime
