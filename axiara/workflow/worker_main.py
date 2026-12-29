"""Background leased orchestration worker CLI entrypoint.

Processes tasks per workspace inside strict RLS-scoped SHORT transactions:
- TX1: acquire lease & persist TaskAttempt (survives hard crashes!)
- TX2: execute verification with fencing check & CAS commit (rolls back cleanly on StaleLeaseError or errors!)
- TX3 (on error): mark task FAILED in a fresh clean transaction without partial writes
- Never logs raw exception messages or payloads.
"""

from __future__ import annotations

import logging
import os
import signal
import socket
import time
from uuid import UUID

from sqlalchemy import text

from axiara.config import get_settings
from axiara.core.errors import StaleLeaseError
from axiara.core.types import TaskStatus
from axiara.db.rls import set_tenant_context
from axiara.db.session import session_scope
from axiara.storage.object_store import LocalObjectStore
from axiara.workflow.leases import acquire_task_lease, commit_task_result
from axiara.workflow.orchestrator import execute_run
from axiara.workflow.outbox import relay_outbox_events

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


def run_worker_once(*, tenant_ids: list[UUID], worker_id: str) -> int:
    settings = get_settings()
    store = LocalObjectStore(settings.object_store_dir)
    processed = 0

    for tid in tenant_ids:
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
            )
            if task is None:
                relay_outbox_events(db, tenant_id=tid)
                continue
            task_id = task.id
            run_id = task.run_id
            token = int(task.fencing_token)

        # TX2: execute & CAS-commit atomically (rolls back EVERYTHING on StaleLeaseError!)
        try:
            with session_scope() as db:
                set_tenant_context(db, tid, f"worker:{worker_id}")
                run = execute_run(
                    db,
                    settings=settings,
                    store=store,
                    run_id=run_id,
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
            # session_scope() already rolled back all partial writes!
            logger.warning("Stale lease rolled back cleanly for task=%s", task_id)
        except Exception as exc:
            # session_scope() already rolled back all partial writes!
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
    if not configured_tenants:
        raise RuntimeError(
            "AXIARA_WORKER_TENANT_IDS must be explicitly configured when running under FORCE ROW LEVEL SECURITY"
        )
    try:
        explicit_ids = [UUID(t.strip()) for t in configured_tenants.split(",") if t.strip()]
    except ValueError as exc:
        raise RuntimeError("AXIARA_WORKER_TENANT_IDS contains an invalid UUID") from exc

    while not _STOP:
        try:
            done = run_worker_once(tenant_ids=explicit_ids, worker_id=worker_id)
            if done == 0:
                time.sleep(1.0)
        except Exception as exc:
            logger.error("Worker loop error type=%s", type(exc).__name__)
            time.sleep(2.0)


if __name__ == "__main__":
    main()
