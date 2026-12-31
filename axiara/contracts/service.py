"""Contract versioning, ambiguity detection, and human approval gates."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from pydantic import ValidationError as PydanticValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.contracts.schemas import AlgebraContractSpec, SqlContractSpec
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import NotFoundError, ValidationError
from axiara.core.types import AdapterKind
from axiara.db.models import Contract, Snapshot
from axiara.verify.algebra.parser import collect_denominators_formula, parse_formula


def detect_ambiguities(adapter: str, spec: dict[str, Any]) -> list[str]:
    """Identify ambiguous interpretations that require explicit human approval."""
    ambiguities: list[str] = []
    if adapter == AdapterKind.ALGEBRA.value:
        params = spec.get("parameters") or []
        domains = spec.get("domain_constraints") or []
        try:
            pred_ast = parse_formula(str(spec["predicate"]))
            denoms = collect_denominators_formula(pred_ast)
            if denoms and not spec.get("assumptions"):
                ambiguities.append("denominator_definedness_assumption_unrecorded")
        except ValidationError:
            ambiguities.append("unparseable_predicate_syntax")
        if params and not domains:
            ambiguities.append("parameter_domain_unspecified")
    elif adapter == AdapterKind.SQL.value:
        if spec.get("oracle_kind") == "none":
            ambiguities.append("no_independent_oracle_selected")
        if spec.get("oracle_kind") in ("ghcn_fraction_exceeding", "ghcn_contract"):
            if not spec.get("target_date"):
                ambiguities.append("missing_target_date")
            if spec.get("accepted_qflags") is None:
                ambiguities.append("accepted_quality_flags_unspecified")
        if spec.get("oracle_kind") == "ghcn_contract":
            if not spec.get("metric"):
                ambiguities.append("missing_metric")
            if spec.get("metric") == "fraction" and (
                spec.get("comparison") is None or spec.get("threshold_celsius") is None
            ):
                ambiguities.append("missing_comparison_or_threshold")
            if not spec.get("element"):
                ambiguities.append("missing_element")
        if not spec.get("units"):
            ambiguities.append("units_unspecified")
    return ambiguities


def create_contract(
    db: Session,
    *,
    tenant_id: UUID,
    actor_id: str,
    title: str,
    adapter: str,
    spec_raw: dict[str, Any],
    classification: str = "unclassified",
    parent_id: UUID | None = None,
    proposed_by: str = "user",
) -> Contract:
    """Validate, hash, detect ambiguities, and persist an immutable contract version."""
    try:
        if adapter == AdapterKind.ALGEBRA.value:
            parsed: AlgebraContractSpec | SqlContractSpec = AlgebraContractSpec.model_validate(spec_raw)
        elif adapter == AdapterKind.SQL.value:
            parsed = SqlContractSpec.model_validate(spec_raw)
            snap = db.get(Snapshot, parsed.snapshot_id)
            if snap is None or snap.tenant_id != tenant_id:
                raise ValidationError("CONTRACT_SNAPSHOT_NOT_FOUND", "Referenced snapshot does not exist")
            if snap.approval_state != "approved":
                raise ValidationError("CONTRACT_SNAPSHOT_NOT_APPROVED", "Referenced snapshot is not approved")
            if snap.invalidated:
                raise ValidationError("CONTRACT_SNAPSHOT_INVALIDATED", "Referenced snapshot has been invalidated")
        else:
            raise ValidationError("UNSUPPORTED_ADAPTER", f"Unsupported adapter '{adapter}'")
    except PydanticValidationError as exc:
        raise ValidationError(
            "CONTRACT_SCHEMA_INVALID",
            "Contract specification failed strict schema validation",
            details={"errors": [{"loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()[:10]]},
        ) from exc

    canonical_spec = parsed.model_dump(mode="json")
    spec_hash = sha256_canonical(canonical_spec)
    ambiguities = detect_ambiguities(adapter, canonical_spec)

    version = 1
    if parent_id is not None:
        parent = db.execute(
            select(Contract).where(Contract.id == parent_id, Contract.tenant_id == tenant_id).with_for_update()
        ).scalar_one_or_none()
        if parent is None:
            raise NotFoundError("PARENT_CONTRACT_NOT_FOUND", "Parent contract not found")
        version = parent.version + 1

    # Model-proposed contracts NEVER start approved!
    approval_state = "needs_review" if (ambiguities or proposed_by != "user") else "draft"

    contract = Contract(
        tenant_id=tenant_id,
        adapter=adapter,
        version=version,
        parent_id=parent_id,
        title=title.strip()[:256],
        canonical_spec=canonical_spec,
        spec_hash=spec_hash,
        ambiguities=ambiguities,
        classification=classification,
        approval_state=approval_state,
        proposed_by=proposed_by,
        created_by=actor_id,
    )
    db.add(contract)
    db.flush()
    return contract


def approve_contract(
    db: Session,
    *,
    contract_id: UUID,
    actor_id: str,
    decision: str = "approved",
    tenant_id: UUID | None = None,
) -> Contract:
    """Explicit human approval gate for a contract version."""
    contract = db.get(Contract, contract_id)
    if contract is None or (tenant_id is not None and contract.tenant_id != tenant_id):
        raise NotFoundError("CONTRACT_NOT_FOUND", "Contract not found")
    if decision not in ("approved", "rejected"):
        raise ValidationError("INVALID_APPROVAL_DECISION", "Decision must be 'approved' or 'rejected'")
    if decision == "approved" and contract.approval_state in ("rejected", "superseded"):
        raise ValidationError("CONTRACT_INVALID_TRANSITION", "Cannot re-approve a rejected or superseded contract")
    contract.approval_state = decision
    contract.approved_by = actor_id
    contract.approved_at = datetime.now(UTC)
    db.flush()
    return contract
