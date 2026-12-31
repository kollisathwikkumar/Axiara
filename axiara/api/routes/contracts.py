"""Contract creation, retrieval, and human approval routes."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Query, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.api.schemas import ApprovalRequest, ContractCreateRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.contracts.service import approve_contract, create_contract
from axiara.core.errors import NotFoundError
from axiara.db.models import Contract
from axiara.db.session import get_db
from axiara.trace.audit import log_audit_event
from axiara.trace.lineage import invalidate_downstream

router = APIRouter(prefix="/v1", tags=["contracts"])


def _serialize_contract(c: Contract) -> dict[str, object]:
    return {
        "id": str(c.id),
        "tenant_id": str(c.tenant_id),
        "adapter": c.adapter,
        "version": c.version,
        "parent_id": str(c.parent_id) if c.parent_id else None,
        "title": c.title,
        "canonical_spec": c.canonical_spec,
        "spec_hash": c.spec_hash,
        "ambiguities": c.ambiguities,
        "classification": c.classification,
        "approval_state": c.approval_state,
        "approved_by": c.approved_by,
        "proposed_by": c.proposed_by,
        "created_at": c.created_at.isoformat(),
    }


@router.post("/contracts", status_code=status.HTTP_201_CREATED)
def create_contract_route(
    body: ContractCreateRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.CONTRACT_CREATE)
    contract = create_contract(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        title=body.title,
        adapter=body.adapter,
        spec_raw=body.spec,
        classification=body.classification,
        parent_id=body.parent_id,
        proposed_by="user",
    )
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="contract.created",
        resource_type="contract",
        resource_id=str(contract.id),
        correlation_id=ctx.correlation_id,
        metadata={
            "adapter": contract.adapter,
            "version": contract.version,
            "approval_state": contract.approval_state,
            "classification": contract.classification,
        },
    )
    db.flush()
    payload = _serialize_contract(contract)
    db.commit()
    return payload


@router.get("/contracts")
def list_contracts(
    limit: int = Query(default=100, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.CONTRACT_READ)
    rows = db.execute(
        select(Contract)
        .where(Contract.tenant_id == ctx.tenant_id)
        .order_by(Contract.created_at.desc(), Contract.id.desc())
        .offset(offset)
        .limit(limit)
    ).scalars().all()
    return {"contracts": [_serialize_contract(c) for c in rows]}


@router.get("/contracts/{contract_id}")
def get_contract(
    contract_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.CONTRACT_READ)
    c = db.get(Contract, contract_id)
    if c is None or c.tenant_id != ctx.tenant_id:
        raise NotFoundError("CONTRACT_NOT_FOUND", "Contract not found")
    return _serialize_contract(c)


@router.get("/contracts/{contract_id}/versions")
def list_contract_versions(
    contract_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.CONTRACT_READ)
    start = db.get(Contract, contract_id)
    if start is None or start.tenant_id != ctx.tenant_id:
        raise NotFoundError("CONTRACT_NOT_FOUND", "Contract not found")
    # Walk up to root and traverse descendants with bounded queries (no full-tenant table scan).
    root = start
    visited_up: set[UUID] = {root.id}
    for _ in range(64):
        if root.parent_id is None or root.parent_id in visited_up:
            break
        parent = db.get(Contract, root.parent_id)
        if parent is None or parent.tenant_id != ctx.tenant_id:
            break
        visited_up.add(parent.id)
        root = parent
    chain: list[Contract] = []
    seen: set[UUID] = set()
    frontier: list[UUID] = [root.id]
    chain.append(root)
    seen.add(root.id)
    max_versions = 100
    while frontier and len(chain) < max_versions:
        children = db.execute(
            select(Contract)
            .where(Contract.tenant_id == ctx.tenant_id, Contract.parent_id.in_(frontier))
            .order_by(Contract.version.asc(), Contract.created_at.asc())
            .limit(max_versions - len(chain))
        ).scalars().all()
        next_frontier: list[UUID] = []
        for child in children:
            if child.id not in seen:
                seen.add(child.id)
                chain.append(child)
                next_frontier.append(child.id)
        frontier = next_frontier
    return {"versions": [_serialize_contract(c) for c in chain]}


@router.post("/contracts/{contract_id}/approve")
def approve_contract_route(
    contract_id: UUID,
    body: ApprovalRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.CONTRACT_APPROVE)
    c = approve_contract(
        db,
        contract_id=contract_id,
        actor_id=ctx.principal.user_id,
        decision=body.decision,
        tenant_id=ctx.tenant_id,
    )
    inv: dict[str, int] = {}
    if body.decision == "rejected":
        inv = invalidate_downstream(db, tenant_id=ctx.tenant_id, root_id=c.id)
    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action=f"contract.{body.decision}",
        resource_type="contract",
        resource_id=str(c.id),
        correlation_id=ctx.correlation_id,
        metadata={"approval_state": c.approval_state, "version": c.version, **inv},
    )
    db.flush()
    payload = _serialize_contract(c)
    if inv:
        payload["downstream_invalidated"] = inv
    db.commit()
    return payload
