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
