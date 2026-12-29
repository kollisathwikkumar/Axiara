"""Verification run submission (idempotent 202), inspection, cancellation, and revisions."""

from __future__ import annotations

from collections.abc import Sequence
from uuid import UUID

from fastapi import APIRouter, Depends, Header, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from axiara.api.schemas import RevisionCreateRequest, RunCreateRequest
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.contracts.service import create_contract
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import NotFoundError, RateLimitError, ValidationError
from axiara.core.types import RunState, TaskStatus
from axiara.db.models import Claim, Contract, Run, Task
from axiara.db.session import get_db
from axiara.storage.object_store import LocalObjectStore
from axiara.trace.audit import log_audit_event
from axiara.workflow.idempotency import check_idempotency
from axiara.workflow.orchestrator import enqueue_verification_task, execute_run
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events
from axiara.workflow.state_machine import TERMINAL_STATES, assert_legal_transition

router = APIRouter(prefix="/v1", tags=["runs"])


def _serialize_run(run: Run, claims: Sequence[Claim] | None = None) -> dict[str, object]:
    out: dict[str, object] = {
        "id": str(run.id),
        "tenant_id": str(run.tenant_id),
        "contract_id": str(run.contract_id),
        "parent_run_id": str(run.parent_run_id) if run.parent_run_id else None,
        "state": run.state,
        "result_status": run.result_status,
        "local_only": run.local_only,
        "blocking_reason": run.blocking_reason,
        "repair_cycles_used": run.repair_cycles_used,
        "max_repair_cycles": run.max_repair_cycles,
        "cancel_requested": run.cancel_requested,
        "summary": run.summary_json,
        "created_at": run.created_at.isoformat(),
        "updated_at": run.updated_at.isoformat(),
    }
    if claims is not None:
        out["claims"] = [
            {
                "id": str(c.id),
                "claim_key": c.claim_key,
                "status": c.status,
                "reason_code": c.reason_code,
                "is_stale": c.is_stale,
                "checker_version": c.checker_version,
                "scope_ref": str(c.scope_ref),
                "predicate": c.predicate,
            }
            for c in claims
        ]
    return out


@router.post("/runs", status_code=status.HTTP_202_ACCEPTED)
def submit_run(
    body: RunCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    if not idempotency_key or len(idempotency_key.strip()) < 4 or len(idempotency_key.strip()) > 128:
        raise ValidationError("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header (4-128 chars) is required")
    idem_key = idempotency_key.strip()

    req_hash = sha256_canonical(body.model_dump(mode="json"))
    existing = check_idempotency(db, tenant_id=ctx.tenant_id, idempotency_key=idem_key, request_hash=req_hash)
    if existing is not None:
        claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == existing.id)).scalars().all()
        return _serialize_run(existing, claims)

    contract = db.get(Contract, body.contract_id)
    if contract is None or contract.tenant_id != ctx.tenant_id:
        raise NotFoundError("CONTRACT_NOT_FOUND", "Contract not found")

    run = Run(
        tenant_id=ctx.tenant_id,
        contract_id=contract.id,
        input_hash=contract.spec_hash,
        idempotency_key=idem_key,
        request_hash=req_hash,
        state=RunState.QUEUED.value,
        result_status="PENDING",
        local_only=body.local_only,
        max_repair_cycles=min(body.max_repair_cycles, settings.max_repair_cycles),
        created_by=ctx.principal.user_id,
    )
    db.add(run)
    db.flush()

    enqueue_outbox_event(
        db,
        tenant_id=ctx.tenant_id,
        run_id=run.id,
        event_type="run.queued",
        safe_payload={"state": RunState.QUEUED.value, "adapter": contract.adapter},
    )
    relay_outbox_events(db, tenant_id=ctx.tenant_id, run_id=run.id)

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="run.submitted",
        resource_type="run",
        resource_id=str(run.id),
        correlation_id=ctx.correlation_id,
        metadata={"adapter": contract.adapter, "local_only": run.local_only},
    )

    if body.execute_sync:
        # Avoid leaving orphaned PENDING tasks when executing synchronously
        store = LocalObjectStore(settings.object_store_dir)
        execute_run(db, settings=settings, store=store, run_id=run.id)
    else:
        enqueue_verification_task(db, run, contract)

    db.flush()
    db.refresh(run)
    claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == run.id)).scalars().all()
    payload = _serialize_run(run, claims)
    db.commit()
    return payload


@router.get("/runs")
def list_runs(
    state: str | None = None,
    result_status: str | None = None,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, list[dict[str, object]]]:
    require_permission(ctx.role, Permission.RUN_READ)
    stmt = select(Run).where(Run.tenant_id == ctx.tenant_id)
    if state:
        stmt = stmt.where(Run.state == state)
    if result_status:
        stmt = stmt.where(Run.result_status == result_status)
    runs = db.execute(stmt.order_by(Run.created_at.desc()).limit(100)).scalars().all()
    return {"runs": [_serialize_run(r) for r in runs]}


@router.get("/runs/{run_id}")
def get_run(
    run_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_READ)
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != ctx.tenant_id:
        raise NotFoundError("RUN_NOT_FOUND", "Run not found")
    claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == run.id)).scalars().all()
    return _serialize_run(run, claims)


@router.post("/runs/{run_id}/cancel")
def cancel_run(
    run_id: UUID,
    ctx: TenantContext = Depends(get_tenant_context),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CANCEL)
    run = db.execute(
        select(Run).where(Run.tenant_id == ctx.tenant_id, Run.id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise NotFoundError("RUN_NOT_FOUND", "Run not found")

    run.cancel_requested = True
    if RunState(run.state) not in TERMINAL_STATES:
        assert_legal_transition(run.state, RunState.CANCELLED)
        run.state = RunState.CANCELLED.value
        run.result_status = "UNKNOWN"
        db.execute(
            update(Task)
            .where(
                Task.tenant_id == ctx.tenant_id,
                Task.run_id == run.id,
                Task.status.in_([TaskStatus.PENDING.value, TaskStatus.LEASED.value]),
            )
            .values(status=TaskStatus.CANCELLED.value, lease_until=None, last_error_code="RUN_CANCELLED")
        )
        enqueue_outbox_event(
            db,
            tenant_id=ctx.tenant_id,
            run_id=run.id,
            event_type="run.cancelled",
            safe_payload={"state": RunState.CANCELLED.value, "reason_code": "USER_CANCELLED"},
        )
        relay_outbox_events(db, tenant_id=ctx.tenant_id, run_id=run.id)

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="run.cancelled",
        resource_type="run",
        resource_id=str(run.id),
        correlation_id=ctx.correlation_id,
        metadata={"state": run.state},
    )
    db.flush()
    db.refresh(run)
    payload = _serialize_run(run)
    db.commit()
    return payload


@router.post("/runs/{run_id}/revisions", status_code=status.HTTP_201_CREATED)
def create_revision(
    run_id: UUID,
    body: RevisionCreateRequest,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    parent_run = db.get(Run, run_id)
    if parent_run is None or parent_run.tenant_id != ctx.tenant_id:
        raise NotFoundError("RUN_NOT_FOUND", "Parent run not found")
    parent_contract = db.get(Contract, parent_run.contract_id)
    if parent_contract is None or parent_contract.tenant_id != ctx.tenant_id:
        raise NotFoundError("CONTRACT_NOT_FOUND", "Parent contract not found")

    if not idempotency_key or len(idempotency_key.strip()) < 4 or len(idempotency_key.strip()) > 128:
        raise ValidationError("IDEMPOTENCY_KEY_REQUIRED", "Idempotency-Key header (4-128 chars) is required")
    idem_key = idempotency_key.strip()
    req_hash = sha256_canonical({"parent_run_id": str(run_id), **body.model_dump(mode="json")})
    existing = check_idempotency(db, tenant_id=ctx.tenant_id, idempotency_key=idem_key, request_hash=req_hash)
    if existing is not None:
        claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == existing.id)).scalars().all()
        return _serialize_run(existing, claims)

    if parent_run.repair_cycles_used >= parent_run.max_repair_cycles:
        raise RateLimitError("REPAIR_CYCLE_LIMIT_EXCEEDED", "Maximum repair cycles reached for this run chain")

    new_contract = create_contract(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        title=body.title or f"{parent_contract.title} (rev {parent_contract.version + 1})",
        adapter=parent_contract.adapter,
        spec_raw=body.revised_spec,
        classification=parent_contract.classification,
        parent_id=parent_contract.id,
        proposed_by="user",
    )

    new_run = Run(
        tenant_id=ctx.tenant_id,
        contract_id=new_contract.id,
        parent_run_id=parent_run.id,
        input_hash=new_contract.spec_hash,
        idempotency_key=idem_key,
        request_hash=req_hash,
        state=RunState.QUEUED.value,
        result_status="PENDING",
        local_only=body.local_only,
        repair_cycles_used=parent_run.repair_cycles_used + 1,
        max_repair_cycles=parent_run.max_repair_cycles,
        created_by=ctx.principal.user_id,
    )
    db.add(new_run)
    db.flush()

    enqueue_outbox_event(
        db,
        tenant_id=ctx.tenant_id,
        run_id=new_run.id,
        event_type="run.queued",
        safe_payload={"state": RunState.QUEUED.value, "parent_run_id": str(parent_run.id)},
    )
    relay_outbox_events(db, tenant_id=ctx.tenant_id, run_id=new_run.id)

    log_audit_event(
        db,
        tenant_id=ctx.tenant_id,
        actor_id=ctx.principal.user_id,
        action="run.revised",
        resource_type="run",
        resource_id=str(new_run.id),
        correlation_id=ctx.correlation_id,
        metadata={"adapter": new_contract.adapter, "local_only": new_run.local_only},
    )

    if body.execute_sync:
        store = LocalObjectStore(settings.object_store_dir)
        execute_run(db, settings=settings, store=store, run_id=new_run.id)
    else:
        enqueue_verification_task(db, new_run, new_contract)

    db.flush()
    db.refresh(new_run)
    claims = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == new_run.id)).scalars().all()
    payload = _serialize_run(new_run, claims)
    db.commit()
    return payload
