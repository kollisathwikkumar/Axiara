"""Reliability tests: idempotency, state machine, leases, fencing tokens, outbox, and evidence validation."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from axiara.core.errors import ConflictError, StaleLeaseError, ValidationError
from axiara.core.types import CheckResult
from axiara.db.models import Evidence
from axiara.db.rls import set_tenant_context
from axiara.trace.evidence import validate_check_result
from axiara.workflow.leases import acquire_task_lease, commit_task_result
from axiara.workflow.state_machine import assert_legal_transition
from tests.conftest import auth_headers, create_workspace_for


def test_idempotency_replay_and_conflict(client: TestClient) -> None:
    owner = f"rel_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"rel-{uuid4().hex[:5]}", "Rel Lab")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    c = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "Simple linear",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 5",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "5"}],
            },
        },
    ).json()

    idem = f"idem-{uuid4().hex[:8]}"
    r1 = client.post("/v1/runs", headers={**hdrs, "Idempotency-Key": idem}, json={"contract_id": c["id"], "local_only": True})
    r2 = client.post("/v1/runs", headers={**hdrs, "Idempotency-Key": idem}, json={"contract_id": c["id"], "local_only": True})
    assert r1.status_code == 202 and r2.status_code == 202
    assert r1.json()["id"] == r2.json()["id"]

    # Reusing key with DIFFERENT payload -> 409 Conflict
    r_conflict = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": idem},
        json={"contract_id": c["id"], "local_only": False},
    )
    assert r_conflict.status_code == 409
    assert r_conflict.json()["reason_code"] == "IDEMPOTENCY_KEY_CONFLICT"


def test_illegal_state_transitions_rejected() -> None:
    with pytest.raises(ConflictError):
        assert_legal_transition("COMPLETED", "RUNNING")
    with pytest.raises(ConflictError):
        assert_legal_transition("QUEUED", "COMPLETED")
    assert_legal_transition("QUEUED", "VALIDATING")
    assert_legal_transition("VERIFYING", "COMPLETED")


def test_expired_lease_reclaim_and_stale_commit_rejected(client: TestClient, app_engine) -> None:
    owner = f"lease_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"lease-{uuid4().hex[:5]}", "Lease Lab")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    c = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "Async queued run",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 1",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "1"}],
            },
        },
    ).json()

    run = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": False},
    ).json()
    assert run["state"] == "QUEUED"

    from uuid import UUID
    tid = UUID(run["tenant_id"])

    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker-1")
        t1 = acquire_task_lease(db, tenant_id=tid, worker_id="worker-1", lease_seconds=5)
        assert t1 is not None
        token1 = int(t1.fencing_token)
        task_id = t1.id
        # Simulate worker-1 crashing and lease expiring
        t1.lease_until = datetime.now(UTC) - timedelta(seconds=10)
        db.commit()

    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker-2")
        t2 = acquire_task_lease(db, tenant_id=tid, worker_id="worker-2", lease_seconds=60)
        assert t2 is not None and t2.id == task_id
        token2 = int(t2.fencing_token)
        assert token2 > token1
        db.commit()

    # Stale worker-1 MUST be rejected!
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker-1")
        with pytest.raises(StaleLeaseError):
            commit_task_result(
                db,
                tenant_id=tid,
                task_id=task_id,
                fencing_token=token1,
                worker_id="worker-1",
                result_json={"stale": True},
            )

    # Fresh worker-2 succeeds!
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker-2")
        commit_task_result(
            db,
            tenant_id=tid,
            task_id=task_id,
            fencing_token=token2,
            worker_id="worker-2",
            result_json={"ok": True},
        )
        db.commit()


def test_evidence_validator_blocks_sql_overclaim_and_tampered_hash(client: TestClient, app_engine) -> None:
    owner = f"ev_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"ev-{uuid4().hex[:5]}", "Evidence Lab")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    c = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "Tamper test",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 7",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "7"}],
            },
        },
    ).json()
    assert client.post(f"/v1/contracts/{c['id']}/approve", headers=hdrs, json={"decision": "approved"}).status_code == 200

    run = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": True},
    ).json()

    from uuid import UUID
    tid = UUID(run["tenant_id"])
    claim_id = UUID(run["claims"][0]["id"])
    scope_ref = UUID(run["claims"][0]["scope_ref"])

    with Session(app_engine) as db:
        set_tenant_context(db, tid, owner)
        # SQL adapter CANNOT claim PROVED_SCOPED!
        with pytest.raises(ValidationError) as exc:
            validate_check_result(
                db,
                tenant_id=tid,
                adapter="sql",
                result=CheckResult(
                    claim_id=claim_id,
                    status="PROVED_SCOPED",
                    evidence_refs=[],
                    scope_ref=scope_ref,
                    engine_version="test",
                    reason_code="OVERCLAIM",
                ),
            )
        assert exc.value.reason_code == "EVIDENCE_STATUS_OVERCLAIM"

        # Tamper evidence payload_json without updating content_hash -> rejected!
        ev = db.execute(text("SELECT id FROM evidence WHERE claim_id = :cid LIMIT 1"), {"cid": claim_id}).scalar_one()
        ev_obj = db.get(Evidence, ev)
        assert ev_obj is not None
        ev_obj.payload_json = {"tampered": True}
        db.flush()

        with pytest.raises(ValidationError) as exc2:
            validate_check_result(
                db,
                tenant_id=tid,
                adapter="algebra",
                result=CheckResult(
                    claim_id=claim_id,
                    status="PROVED_SCOPED",
                    evidence_refs=[ev_obj.id],
                    scope_ref=scope_ref,
                    engine_version="test",
                    reason_code="TAMPERED",
                ),
            )
        assert exc2.value.reason_code == "EVIDENCE_INTEGRITY_FAILED"
        db.rollback()


def test_split_phase_cancellation_prevents_completion_and_kills_compute(client: TestClient, app_engine) -> None:
    import threading
    import time
    from uuid import UUID

    from axiara.config import get_settings
    from axiara.core.types import RunState, TaskStatus
    from axiara.db.models import Run
    from axiara.storage.factory import create_object_store
    from axiara.workflow.leases import acquire_task_lease, commit_task_result
    from axiara.workflow.orchestrator import (
        ComputeOutcome,
        compute_run_verification,
        finalize_run_execution,
        prepare_run_execution,
    )

    owner = f"cnc_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"cnc-{uuid4().hex[:5]}", "Cancel Lab")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    c = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "Slow cancel test",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 3",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "3"}],
            },
        },
    ).json()
    assert client.post(f"/v1/contracts/{c['id']}/approve", headers=hdrs, json={"decision": "approved"}).status_code == 200

    run_resp = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": False},
    ).json()
    tid = UUID(run_resp["tenant_id"])
    rid = UUID(run_resp["id"])
    settings = get_settings()
    store = create_object_store(settings)

    # 1. Worker acquires lease (TX1) and prepares run (TX2a), committing and RELEASING row locks!
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker:test")
        task = acquire_task_lease(db, tenant_id=tid, worker_id="worker:test", lease_seconds=30)
        assert task is not None
        task_id = task.id
        token = int(task.fencing_token)
        db.commit()

    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker:test")
        run_row, prepared = prepare_run_execution(
            db, settings=settings, store=store, run_id=rid, expected_fencing_token=token
        )
        assert prepared is not None
        assert run_row.state == RunState.RUNNING.value
        db.commit()

    # 2. While worker holds NO row lock, cancel endpoint records cancel_requested promptly and truthfully!
    cancel_resp = client.post(f"/v1/runs/{rid}/cancel", headers=hdrs)
    assert cancel_resp.status_code == 200, cancel_resp.text
    cancel_data = cancel_resp.json()
    assert cancel_data["cancel_requested"] is True
    assert cancel_data["state"] == RunState.RUNNING.value

    # 3. A delayed worker trying to finalize COMPLETED MUST be rejected by StaleLeaseError!
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker:test")
        with pytest.raises(StaleLeaseError):
            finalize_run_execution(
                db,
                settings=settings,
                prepared=prepared,
                outcome=ComputeOutcome(adapter="algebra", duration_ms=10, cancelled=True),
                expected_fencing_token=token,
            )
        db.rollback()

    # 4. Finalizing cancellation moves both Run and Task cleanly to CANCELLED (never COMPLETED).
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker:test")
        r_obj = db.get(Run, rid)
        assert r_obj is not None
        r_obj.state = RunState.CANCELLED.value
        r_obj.result_status = "UNKNOWN"
        commit_task_result(
            db,
            tenant_id=tid,
            task_id=task_id,
            fencing_token=token,
            worker_id="worker:test",
            result_json={"run_state": "CANCELLED"},
            final_status=TaskStatus.CANCELLED.value,
            error_code="RUN_CANCELLED",
        )
        db.commit()

    after = client.get(f"/v1/runs/{rid}", headers=hdrs).json()
    assert after["state"] == "CANCELLED"
    assert after["cancel_requested"] is True

    # 5. Subprocess cancel_event terminates algebra compute promptly when signalled.
    cancel_evt = threading.Event()
    cancel_evt.set()
    t0 = time.monotonic()
    outcome = compute_run_verification(prepared, settings=settings, cancel_event=cancel_evt)
    assert outcome.cancelled is True
    assert (time.monotonic() - t0) < 2.0

    # 6. Lease acquisition ignores tasks whose run already has cancel_requested=True.
    run2 = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": False},
    ).json()
    client.post(f"/v1/runs/{run2['id']}/cancel", headers=hdrs)
    with Session(app_engine) as db:
        set_tenant_context(db, tid, "worker:test2")
        assert acquire_task_lease(db, tenant_id=tid, worker_id="worker:test2", lease_seconds=30) is None
        t_rows = db.execute(text("SELECT status FROM tasks WHERE run_id = :rid"), {"rid": UUID(run2["id"])}).scalars().all()
        assert t_rows == ["CANCELLED"]
