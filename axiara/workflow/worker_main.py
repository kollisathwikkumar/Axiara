"""Background leased orchestration worker CLI entrypoint.

Processes tasks per workspace inside strict RLS-scoped SHORT transactions (no DB lock held
during solver/SQL execution!):
- TX1: acquire lease & persist TaskAttempt (survives hard crashes!)
- TX2a: prepare run, record Shield decision, transition to RUNNING, commit & release lock
- Compute: run isolated subprocess with background heartbeat checking lease & cancel_requested
- TX2b: re-check cancellation & fencing token atomically, commit COMPLETED or CANCELLED
- TX3 (on error): mark task FAILED in a fresh clean transaction without partial writes
- Never logs raw exception messages or payloads.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import threading
import time
from uuid import UUID

from sqlalchemy import select, text

from axiara import __version__
from axiara.auth.service_assertion import purge_expired_nonces
from axiara.config import get_settings
from axiara.core.errors import StaleLeaseError
from axiara.core.types import RunState, TaskStatus, VerificationStatus
from axiara.db.models import Run
from axiara.db.rls import set_tenant_context
from axiara.db.session import session_scope
from axiara.storage.factory import create_object_store
from axiara.workflow.leases import acquire_task_lease, commit_task_result, heartbeat_lease
from axiara.workflow.orchestrator import (
    compute_run_verification,
    finalize_run_execution,
    prepare_run_execution,
)
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events
from axiara.workflow.state_machine import TERMINAL_STATES, assert_legal_transition

logger = logging.getLogger("axiara.worker")
_STOP = False


def _handle_stop(_signum, _frame) -> None:
    global _STOP
    _STOP = True


def _assert_non_privileged_db_role() -> None:
    with session_scope() as db:
        row = db.execute(
            text("SELECT rolsuper, rolbypassrls FROM pg_roles WHERE rolname = current_user")
        ).one()
        if bool(row[0]) or bool(row[1]):
            raise RuntimeError("Axiara worker must NOT run with SUPERUSER or BYPASSRLS privileges")


def record_worker_heartbeat(*, worker_id: str, active_tasks: int = 0) -> None:
    """Record operational heartbeat without exposing any tenant data."""
    with session_scope() as db:
        db.execute(
            text(
                "INSERT INTO worker_heartbeats (worker_id, role, hostname, version, active_tasks, last_heartbeat_at) "
                "VALUES (:wid, 'worker', :host, :ver, :active, now()) "
                "ON CONFLICT (worker_id) DO UPDATE SET "
                "active_tasks = EXCLUDED.active_tasks, "
                "version = EXCLUDED.version, "
                "last_heartbeat_at = now()"
            ),
            {
                "wid": worker_id[:128],
                "host": socket.gethostname()[:128],
                "ver": __version__[:64],
                "active": max(0, int(active_tasks)),
            },
        )


def discover_active_tenants(*, limit: int = 100, allowlist: list[UUID] | None = None) -> list[UUID]:
    """Discover tenants with queued or expired-lease tasks via narrow SECURITY DEFINER function."""
    with session_scope() as db:
        rows = db.execute(
            text("SELECT tenant_id FROM axiara_active_work_tenants(:lim)"),
            {"lim": max(1, min(int(limit), 500))},
        ).scalars().all()
    discovered = [UUID(str(r)) for r in rows]
    if allowlist:
        allowed = set(allowlist)
        return [tid for tid in discovered if tid in allowed]
    return discovered


def _finalize_cancelled_run(
    *,
    tenant_id: UUID,
    run_id: UUID,
    task_id: UUID,
    fencing_token: int,
    worker_id: str,
) -> None:
    """Record CANCELLED on both Run and Task in a short transaction when cancellation wins."""
    with session_scope() as db:
        set_tenant_context(db, tenant_id, f"worker:{worker_id}")
        run = db.execute(
            select(Run).where(Run.tenant_id == tenant_id, Run.id == run_id).with_for_update()
        ).scalar_one_or_none()
        if run is not None and RunState(run.state) not in TERMINAL_STATES and run.cancel_requested:
            assert_legal_transition(run.state, RunState.CANCELLED)
            run.state = RunState.CANCELLED.value
            run.result_status = VerificationStatus.UNKNOWN.value
            enqueue_outbox_event(
                db,
                tenant_id=tenant_id,
                run_id=run_id,
                event_type="run.cancelled",
                safe_payload={"state": RunState.CANCELLED.value, "reason_code": "USER_CANCELLED"},
            )
            relay_outbox_events(db, tenant_id=tenant_id, run_id=run_id)
        try:
            commit_task_result(
                db,
                tenant_id=tenant_id,
                task_id=task_id,
                fencing_token=fencing_token,
                worker_id=worker_id,
                result_json={"run_state": RunState.CANCELLED.value, "reason_code": "RUN_CANCELLED"},
                final_status=TaskStatus.CANCELLED.value,
                error_code="RUN_CANCELLED",
            )
        except StaleLeaseError:
            logger.warning("Stale lease during cancel finalization task=%s", task_id)


def _heartbeat_loop(
    *,
    tenant_id: UUID,
    task_id: UUID,
    fencing_token: int,
    worker_id: str,
    lease_seconds: int,
    cancel_event: threading.Event,
    stop_event: threading.Event,
) -> None:
    interval = max(0.25, min(2.0, lease_seconds / 4.0))
    while not stop_event.wait(interval):
        try:
            with session_scope() as db:
                set_tenant_context(db, tenant_id, f"worker:{worker_id}")
                heartbeat_lease(
                    db,
                    tenant_id=tenant_id,
                    task_id=task_id,
                    fencing_token=fencing_token,
                    worker_id=worker_id,
                    lease_seconds=lease_seconds,
                )
        except StaleLeaseError:
            cancel_event.set()
            return
        except Exception as exc:
            logger.warning("Heartbeat transient error task=%s error_type=%s", task_id, type(exc).__name__)


def run_worker_once(*, tenant_ids: list[UUID] | None, worker_id: str) -> int:
    settings = get_settings()
    store = create_object_store(settings)
    processed = 0
    target_tenants = (
        tenant_ids
        if tenant_ids is not None
        else discover_active_tenants(limit=100)
    )
    record_worker_heartbeat(worker_id=worker_id, active_tasks=0)

    for tid in target_tenants:
        # TX1: acquire expiring lease and commit TaskAttempt durably
        task_id: UUID | None = None
        run_id: UUID | None = None
        token = 0
        with session_scope() as db:
            set_tenant_context(db, tid, f"worker:{worker_id}")
            task = acquire_task_lease(
                db,
                tenant_id=tid,
                worker_id=worker_id,
                lease_seconds=settings.lease_duration_seconds,
                max_tenant_concurrent=settings.tenant_concurrency_cap,
            )
            if task is None:
                relay_outbox_events(db, tenant_id=tid)
                continue
            task_id = task.id
            run_id = task.run_id
            token = int(task.fencing_token)

        # TX2a: prepare & release DB row lock BEFORE long-running solver/SQL subprocess!
        prepared = None
        try:
            with session_scope() as db:
                set_tenant_context(db, tid, f"worker:{worker_id}")
                run, prepared = prepare_run_execution(
                    db,
                    settings=settings,
                    store=store,
                    run_id=run_id,
                    expected_fencing_token=token,
                )
                if prepared is None:
                    final_task = TaskStatus.CANCELLED.value if run.state == RunState.CANCELLED.value else TaskStatus.COMPLETED.value
                    commit_task_result(
                        db,
                        tenant_id=tid,
                        task_id=task_id,
                        fencing_token=token,
                        worker_id=worker_id,
                        result_json={"run_state": run.state, "result_status": run.result_status},
                        final_status=final_task,
                    )
                    relay_outbox_events(db, tenant_id=tid, run_id=run_id)
                    processed += 1
                    continue

            # Lock-free compute phase with active lease heartbeat & cooperative cancel monitor
            cancel_event = threading.Event()
            stop_hb = threading.Event()
            hb = threading.Thread(
                target=_heartbeat_loop,
                kwargs={
                    "tenant_id": tid,
                    "task_id": task_id,
                    "fencing_token": token,
                    "worker_id": worker_id,
                    "lease_seconds": settings.lease_duration_seconds,
                    "cancel_event": cancel_event,
                    "stop_event": stop_hb,
                },
                daemon=True,
            )
            hb.start()
            try:
                outcome = compute_run_verification(prepared, settings=settings, cancel_event=cancel_event)
            finally:
                stop_hb.set()
                hb.join(timeout=2.0)

            if outcome.cancelled:
                _finalize_cancelled_run(
                    tenant_id=tid,
                    run_id=run_id,
                    task_id=task_id,
                    fencing_token=token,
                    worker_id=worker_id,
                )
                processed += 1
                continue

            # TX2b: atomic fenced commit (rolls back EVERYTHING on StaleLeaseError / late cancel!)
            with session_scope() as db:
                set_tenant_context(db, tid, f"worker:{worker_id}")
                run = finalize_run_execution(
                    db,
                    settings=settings,
                    prepared=prepared,
                    outcome=outcome,
                    expected_fencing_token=token,
                )
                commit_task_result(
                    db,
                    tenant_id=tid,
                    task_id=task_id,
                    fencing_token=token,
                    worker_id=worker_id,
                    result_json={"run_state": run.state, "result_status": run.result_status},
                    final_status=TaskStatus.COMPLETED.value,
                )
                relay_outbox_events(db, tenant_id=tid, run_id=run_id)
                processed += 1
        except StaleLeaseError:
            # session_scope() already rolled back all partial completion writes!
            logger.warning("Stale or cancelled lease rolled back cleanly for task=%s", task_id)
            try:
                _finalize_cancelled_run(
                    tenant_id=tid,
                    run_id=run_id,
                    task_id=task_id,
                    fencing_token=token,
                    worker_id=worker_id,
                )
            except Exception as exc:
                logger.warning("Cancel finalization skipped task=%s error_type=%s", task_id, type(exc).__name__)
        except Exception as exc:
            err_code = type(exc).__name__.upper()
            logger.error("Task execution failed task=%s error_type=%s", task_id, err_code)
            try:
                with session_scope() as db:
                    set_tenant_context(db, tid, f"worker:{worker_id}")
                    commit_task_result(
                        db,
                        tenant_id=tid,
                        task_id=task_id,
                        fencing_token=token,
                        worker_id=worker_id,
                        result_json={"error": err_code},
                        final_status=TaskStatus.FAILED.value,
                        error_code=err_code,
                    )
            except StaleLeaseError:
                logger.warning("Stale lease rejected during failure recording task=%s", task_id)
    return processed


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    signal.signal(signal.SIGTERM, _handle_stop)
    signal.signal(signal.SIGINT, _handle_stop)
    worker_id = f"{socket.gethostname()}-{os.getpid()}"
    logger.info("Axiara worker started: %s", worker_id)

    _assert_non_privileged_db_role()

    configured_tenants = os.getenv("AXIARA_WORKER_TENANT_IDS", "").strip()
    pinned_ids: list[UUID] | None = None
    if configured_tenants:
        try:
            pinned_ids = [UUID(t.strip()) for t in configured_tenants.split(",") if t.strip()]
        except ValueError as exc:
            raise RuntimeError("AXIARA_WORKER_TENANT_IDS contains an invalid UUID") from exc
        logger.info("Worker pinned to %d explicit tenant(s)", len(pinned_ids))
    else:
        logger.info("Worker using controlled dynamic active-tenant discovery (NOBYPASSRLS)")

    last_purge = 0.0
    while not _STOP:
        try:
            now_mono = time.monotonic()
            if (now_mono - last_purge) >= 60.0:
                try:
                    with session_scope() as db:
                        purged = purge_expired_nonces(db, batch_size=500)
                        if purged:
                            logger.info("Purged %d expired bridge nonce(s)", purged)
                except Exception as exc:
                    logger.warning("Bounded nonce purge skipped error_type=%s", type(exc).__name__)
                last_purge = now_mono

            tenants_this_tick = (
                discover_active_tenants(limit=100, allowlist=pinned_ids)
                if pinned_ids is not None
                else None
            )
            done = run_worker_once(tenant_ids=tenants_this_tick, worker_id=worker_id)
            if done == 0:
                time.sleep(1.0)
        except Exception as exc:
            logger.error("Worker loop error type=%s", type(exc).__name__)
            time.sleep(2.0)


if __name__ == "__main__":
    main()
