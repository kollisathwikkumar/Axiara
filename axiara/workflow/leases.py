"""Expiring task leases, fencing tokens, heartbeats, and compare-and-swap (CAS) commits."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import and_, func, or_, select, update
from sqlalchemy.orm import Session

from axiara.core.errors import StaleLeaseError
from axiara.core.types import TaskStatus
from axiara.db.models import Run, Task, TaskAttempt


def acquire_task_lease(
    db: Session,
    *,
    tenant_id: UUID,
    worker_id: str,
    lease_seconds: int = 60,
    max_tenant_concurrent: int | None = None,
) -> Task | None:
    """Atomically acquire a PENDING or expired LEASED task using FOR UPDATE SKIP LOCKED.

    Enforces `max_tenant_concurrent` active non-expired leased tasks when provided.
    """
    now = datetime.now(UTC)
    if max_tenant_concurrent is not None and max_tenant_concurrent > 0:
        active_leased = int(
            db.execute(
                select(func.count(Task.id)).where(
                    Task.tenant_id == tenant_id,
                    Task.status == TaskStatus.LEASED.value,
                    or_(Task.lease_until.is_(None), Task.lease_until >= now),
                )
            ).scalar_one()
        )
        if active_leased >= max_tenant_concurrent:
            return None

    active_run = select(Run.id).where(
        Run.tenant_id == tenant_id,
        Run.id == Task.run_id,
        Run.cancel_requested.is_(False),
    ).exists()
    task = db.execute(
        select(Task)
        .where(
            Task.tenant_id == tenant_id,
            or_(
                Task.status == TaskStatus.PENDING.value,
                and_(Task.status == TaskStatus.LEASED.value, Task.lease_until < now),
            ),
            Task.attempt_no < Task.max_attempts,
            active_run,
        )
        .order_by(Task.created_at.asc(), Task.id.asc())
        .limit(1)
        .with_for_update(skip_locked=True)
    ).scalar_one_or_none()

    if task is None:
        return None

    # Close any superseded prior LEASED attempt row as EXPIRED
    if task.status == TaskStatus.LEASED.value:
        db.execute(
            update(TaskAttempt)
            .where(
                TaskAttempt.tenant_id == tenant_id,
                TaskAttempt.task_id == task.id,
                TaskAttempt.status == "LEASED",
            )
            .values(status="EXPIRED", reason_code="LEASE_RECLAIMED", finished_at=now)
        )

    task.status = TaskStatus.LEASED.value
    task.lease_owner = worker_id
    task.lease_until = now + timedelta(seconds=lease_seconds)
    task.fencing_token = int(task.fencing_token) + 1
    task.attempt_no = int(task.attempt_no) + 1

    db.add(
        TaskAttempt(
            tenant_id=tenant_id,
            task_id=task.id,
            attempt_no=task.attempt_no,
            fencing_token=task.fencing_token,
            worker_id=worker_id,
            status="LEASED",
        )
    )
    db.flush()
    return task


def verify_active_lease(
    db: Session,
    *,
    tenant_id: UUID,
    run_id: UUID,
    expected_fencing_token: int,
) -> None:
    """Assert the run still has an active non-expired leased task matching expected_fencing_token."""
    now = datetime.now(UTC)
    active = db.execute(
        select(Task.id).where(
            Task.tenant_id == tenant_id,
            Task.run_id == run_id,
            Task.status == TaskStatus.LEASED.value,
            Task.fencing_token == expected_fencing_token,
            or_(Task.lease_until.is_(None), Task.lease_until >= now),
        )
    ).scalar_one_or_none()
    if active is None:
        raise StaleLeaseError("STALE_LEASE_TOKEN", "Fencing token is no longer active for this run")


def heartbeat_lease(
    db: Session,
    *,
    tenant_id: UUID,
    task_id: UUID,
    fencing_token: int,
    worker_id: str,
    lease_seconds: int = 60,
) -> None:
    now = datetime.now(UTC)
    new_until = now + timedelta(seconds=lease_seconds)
    non_cancelled_run = select(Run.id).where(
        Run.tenant_id == tenant_id,
        Run.id == Task.run_id,
        Run.cancel_requested.is_(False),
    ).exists()
    res = db.execute(
        update(Task)
        .where(
            Task.tenant_id == tenant_id,
            Task.id == task_id,
            Task.status == TaskStatus.LEASED.value,
            Task.fencing_token == fencing_token,
            Task.lease_owner == worker_id,
            Task.lease_until >= now,
            non_cancelled_run,
        )
        .values(lease_until=new_until)
    )
    if (getattr(res, "rowcount", 0) or 0) != 1:
        raise StaleLeaseError("LEASE_HEARTBEAT_REJECTED", "Lease expired, cancelled, or fenced by newer worker")
    db.flush()


def commit_task_result(
    db: Session,
    *,
    tenant_id: UUID,
    task_id: UUID,
    fencing_token: int,
    worker_id: str,
    result_json: dict[str, Any],
    final_status: str = TaskStatus.COMPLETED.value,
    error_code: str | None = None,
) -> None:
    """Compare-and-swap task completion guarded by fencing_token + worker_id + non-cancelled."""
    non_cancelled_run = select(Run.id).where(
        Run.tenant_id == tenant_id,
        Run.id == Task.run_id,
        Run.cancel_requested.is_(False),
    ).exists()
    conditions = [
        Task.tenant_id == tenant_id,
        Task.id == task_id,
        Task.status == TaskStatus.LEASED.value,
        Task.fencing_token == fencing_token,
        Task.lease_owner == worker_id,
    ]
    if final_status == TaskStatus.COMPLETED.value:
        conditions.append(non_cancelled_run)
    res = db.execute(
        update(Task)
        .where(*conditions)
        .values(
            status=final_status,
            result_json=result_json,
            last_error_code=error_code,
            lease_until=None,
        )
    )
    if (getattr(res, "rowcount", 0) or 0) != 1:
        raise StaleLeaseError("STALE_COMMIT_REJECTED", "Stale or cancelled worker cannot commit task result")

    db.execute(
        update(TaskAttempt)
        .where(
            TaskAttempt.tenant_id == tenant_id,
            TaskAttempt.task_id == task_id,
            TaskAttempt.fencing_token == fencing_token,
        )
        .values(
            status=final_status,
            reason_code=error_code,
            finished_at=datetime.now(UTC),
        )
    )
    db.flush()
