"""Comprehensive staging-like E2E, concurrency, failure-drill, replay, and reconciliation tests."""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from pathlib import Path
from uuid import UUID, uuid4

import httpx
import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session

from axiara.api.app import create_app
from axiara.api.routes.health import reset_readiness_caches
from axiara.auth.service_assertion import (
    purge_expired_nonces,
    record_nonce_db,
)
from axiara.config import get_settings, reset_settings_cache
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import AxiaraError, NotFoundError, RateLimitError, ValidationError
from axiara.core.types import CheckResult
from axiara.db.models import Evidence, Run
from axiara.db.rls import set_tenant_context
from axiara.reason.gateway import PostgresGatewayRateLimiter
from axiara.storage.factory import create_object_store
from axiara.trace.evidence import validate_check_result
from axiara.trace.manifests import sign_manifest
from axiara.trace.replay import replay_run
from axiara.verify.algebra.worker import _kill_process_tree
from axiara.verify.runner_service import create_runner_app
from axiara.workflow.leases import acquire_task_lease
from axiara.workflow.orchestrator import (
    compute_run_verification,
    finalize_run_execution,
    prepare_run_execution,
)
from axiara.workflow.worker_main import record_worker_heartbeat, run_worker_once
from scripts.reconcile_d1_to_pg import reconcile_export
from tests.conftest import auth_headers, create_workspace_for


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_concurrent_nonce_replay_and_bounded_purge(app_engine) -> None:
    jti = f"race-{uuid4().hex}"
    exp = int(time.time()) + 10

    def _try(_i: int) -> bool:
        with Session(app_engine) as db:
            ok = record_nonce_db(db, jti, exp)
            db.commit()
            return ok

    with ThreadPoolExecutor(max_workers=5) as ex:
        results = list(ex.map(_try, range(5)))
    assert results.count(True) == 1
    assert results.count(False) == 4

    # Purge only deletes past-retention rows; keeps nonces within skew margin!
    expired_jti = f"old-{uuid4().hex}"
    skew_jti = f"skewkeep-{uuid4().hex}"
    with Session(app_engine) as db:
        db.execute(
            text("INSERT INTO bridge_nonces (jti, expires_at) VALUES (:j, :e)"),
            {"j": expired_jti, "e": datetime.now(UTC) - timedelta(seconds=10)},
        )
        assert record_nonce_db(db, skew_jti, int(time.time()) - 3) is True
        db.commit()

    with Session(app_engine) as db:
        purged = purge_expired_nonces(db, batch_size=50)
        db.commit()
        assert purged >= 1
        assert db.execute(text("SELECT 1 FROM bridge_nonces WHERE jti = :j"), {"j": expired_jti}).scalar_one_or_none() is None
        assert db.execute(text("SELECT 1 FROM bridge_nonces WHERE jti = :j"), {"j": skew_jti}).scalar_one_or_none() == 1


def test_concurrent_owner_deletions_preserve_at_least_one_owner(test_db_urls: tuple[str, str]) -> None:
    client = TestClient(create_app())
    o1 = f"co1_{uuid4().hex[:6]}"
    o2 = f"co2_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, o1, f"co-{uuid4().hex[:6]}", "Concurrent Owners")
    ws_id = ws["id"]

    # Add o2 as admin, then transfer/promote o2 via direct SQL? Better: use owner row setup via mig_url to create 2-owner workspace cleanly.
    mig_url, _ = test_db_urls
    mig_eng = create_engine(mig_url, future=True)
    try:
        with Session(mig_eng) as db:
            set_tenant_context(db, UUID(ws_id), o1)
            db.execute(
                text(
                    "INSERT INTO memberships (id, tenant_id, user_id, email, role) "
                    "VALUES (:id, :tid, :uid, :em, 'owner')"
                ),
                {"id": uuid4(), "tid": UUID(ws_id), "uid": o2, "em": f"{o2}@example.test"},
            )
            db.commit()
    finally:
        mig_eng.dispose()

    def _revoke(actor: str, target: str) -> int:
        c = TestClient(create_app())
        r = c.delete(f"/v1/workspaces/{ws_id}/memberships/{target}", headers=auth_headers(actor, ws_id))
        return r.status_code

    with ThreadPoolExecutor(max_workers=2) as ex:
        f1 = ex.submit(_revoke, o1, o2)
        f2 = ex.submit(_revoke, o2, o1)
        codes = sorted([f1.result(), f2.result()])
    # The loser either gets 409 (serialized at workspace lock with owner check) or 403
    # (membership already deleted before resolve_tenant_context ran). Never [200, 200]!
    assert codes[0] == 200 and codes[1] in (403, 409), f"Expected [200, 403|409], got {codes}"

    # Verify directly in DB that exactly ONE owner remains!
    mig_eng = create_engine(mig_url, future=True)
    try:
        with Session(mig_eng) as db:
            set_tenant_context(db, UUID(ws_id), o1)
            owners = db.execute(
                text("SELECT user_id FROM memberships WHERE tenant_id = :tid AND role = 'owner'"),
                {"tid": UUID(ws_id)},
            ).scalars().all()
            assert len(owners) == 1, f"Expected exactly 1 surviving owner, got {owners}"
    finally:
        mig_eng.dispose()


def test_owner_transfer_requires_fresh_reauth_and_slug_confirmation(client: TestClient) -> None:
    owner = f"reauth_{uuid4().hex[:6]}"
    member = f"mem_{uuid4().hex[:6]}"
    slug = f"ra-{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, slug, "Reauth WS")
    ws_id = ws["id"]
    hdr = auth_headers(owner, ws_id)
    assert client.post(f"/v1/workspaces/{ws_id}/memberships", headers=hdr, json={"user_id": member, "role": "analyst"}).status_code == 201

    # Stale JWT issued 10 minutes ago -> 401 REAUTH_REQUIRED
    s = get_settings()
    stale_tok = jwt.encode(
        {
            "sub": owner,
            "iss": s.oidc_issuer,
            "aud": s.oidc_audience,
            "iat": int(time.time()) - 600,
            "exp": int(time.time()) + 3600,
        },
        s.dev_jwt_secret,
        algorithm="HS256",
    )
    stale_r = client.post(
        f"/v1/workspaces/{ws_id}/transfer-owner",
        headers={"Authorization": f"Bearer {stale_tok}", "X-Workspace-Id": ws_id},
        json={"new_owner_user_id": member, "confirm_slug": slug},
    )
    assert stale_r.status_code == 401
    assert stale_r.json()["reason_code"] == "REAUTH_REQUIRED"

    # Wrong confirmation slug -> 422
    bad_slug = client.post(
        f"/v1/workspaces/{ws_id}/transfer-owner",
        headers=hdr,
        json={"new_owner_user_id": member, "confirm_slug": "wrong-slug"},
    )
    assert bad_slug.status_code == 422


def test_auth_mode_strictly_disables_unused_bearer_or_bridge_headers(test_db_urls: tuple[str, str]) -> None:
    secret = "k" * 40
    os.environ["AXIARA_AUTH_MODE"] = "bridge"
    os.environ["AXIARA_BRIDGE_ASSERTION_KEYS"] = json.dumps({"b1": secret})
    os.environ["AXIARA_BRIDGE_ACTIVE_KID"] = "b1"
    reset_settings_cache()
    try:
        c = TestClient(create_app())
        r = c.get("/v1/workspaces", headers=auth_headers("alice"))
        assert r.status_code == 401
        assert r.json()["reason_code"] == "BEARER_AUTH_DISABLED"

        both = c.get(
            "/v1/workspaces",
            headers={
                **auth_headers("alice"),
                "X-Axiara-Assertion": "dummy.assertion.token",
            },
        )
        assert both.status_code == 401
        assert both.json()["reason_code"] == "AMBIGUOUS_AUTH_HEADERS"
    finally:
        for k in ("AXIARA_AUTH_MODE", "AXIARA_BRIDGE_ASSERTION_KEYS", "AXIARA_BRIDGE_ACTIVE_KID"):
            os.environ.pop(k, None)
        reset_settings_cache()


def test_shared_postgres_egress_quota_blocks_burst_and_fails_closed(test_db_urls: tuple[str, str]) -> None:
    bucket = f"tenant:{uuid4().hex}"
    lim1 = PostgresGatewayRateLimiter(per_minute=3, per_day=10)
    lim2 = PostgresGatewayRateLimiter(per_minute=3, per_day=10)

    def _hit(i: int) -> bool:
        lim = lim1 if i % 2 == 0 else lim2
        try:
            lim.check_and_record(bucket)
            return True
        except RateLimitError:
            return False

    with ThreadPoolExecutor(max_workers=6) as ex:
        outcomes = list(ex.map(_hit, range(6)))
    assert outcomes.count(True) == 3
    assert outcomes.count(False) == 3

    # Failing DB connection MUST fail closed with 503 GATEWAY_QUOTA_UNAVAILABLE!
    from unittest.mock import patch

    with patch("axiara.reason.gateway.session_scope") as mock_scope:
        from sqlalchemy.exc import OperationalError

        mock_scope.side_effect = OperationalError("SELECT 1", {}, Exception("db down"))
        with pytest.raises(AxiaraError) as exc:
            lim1.check_and_record(f"down:{uuid4().hex}")
        assert exc.value.status_code == 503
        assert exc.value.reason_code == "GATEWAY_QUOTA_UNAVAILABLE"


def test_isolated_checker_runner_auth_and_execution() -> None:
    secret = "r" * 40
    os.environ["AXIARA_CHECKER_RUNNER_SECRET"] = secret
    try:
        rc = TestClient(create_runner_app())
        assert rc.get("/healthz").status_code == 200
        payload = {
            "variable": "x",
            "parameters": [],
            "predicate": "x = 3",
            "domain_constraints": [],
            "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "3"}],
            "timeout_seconds": 5,
            "memory_mb": 256,
        }
        assert rc.post("/v1/check/algebra", json=payload).status_code == 401
        ok = rc.post("/v1/check/algebra", json=payload, headers={"X-Axiara-Runner-Secret": secret})
        assert ok.status_code == 200
        assert ok.json()["status"] == "PROVED_SCOPED"
    finally:
        os.environ.pop("AXIARA_CHECKER_RUNNER_SECRET", None)


def test_kill_process_tree_terminates_grandchild() -> None:
    script = (
        "import subprocess, sys, time; "
        "c = subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(30)']); "
        "print(c.pid, flush=True); "
        "time.sleep(30)"
    )
    proc = subprocess.Popen(
        [sys.executable, "-c", script],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    assert proc.stdout is not None
    grandchild_pid = int(proc.stdout.readline().strip())
    _kill_process_tree(proc)
    time.sleep(0.2)
    with pytest.raises(ProcessLookupError):
        os.kill(grandchild_pid, 0)


def test_task_queue_index_direct_read_denied_for_app_role(app_engine) -> None:
    with app_engine.connect() as conn:
        with pytest.raises(Exception) as exc:
            conn.execute(text("SELECT * FROM task_queue_index LIMIT 1"))
        assert "permission denied" in str(exc.value).lower()


def test_mid_run_dependency_invalidation_plan_trace_replay_and_rotation(client: TestClient, app_engine) -> None:
    owner = f"mid_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"mid-{uuid4().hex[:6]}", "MidRun WS")
    ws_id = ws["id"]
    hdr = auth_headers(owner, ws_id)

    # 1. Source + snapshot + approved SQL contract
    src = client.post(
        "/v1/sources",
        headers=hdr,
        json={
            "slug": f"ghcn-{uuid4().hex[:6]}",
            "name": "GHCN Replay",
            "connector_id": "noaa_ghcn_daily",
            "owner": "ops",
            "license": "public-domain",
            "access_scope": "public",
            "origin_kind": "test_synthetic",
        },
    ).json()
    csv_text = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S2,2024-07-15,TMAX,280,\n"
    )
    snap = client.post(
        f"/v1/sources/{src['id']}/ingestions",
        headers=hdr,
        json={"format_kind": "csv", "inline_content": csv_text, "origin_kind": "test_synthetic"},
    ).json()
    assert client.post(f"/v1/snapshots/{snap['id']}/approve", headers=hdr, json={"decision": "approved"}).status_code == 200
    c_sql = client.post(
        "/v1/contracts",
        headers=hdr,
        json={
            "title": "MidRun SQL",
            "adapter": "sql",
            "classification": "public",
            "spec": {
                "adapter": "sql",
                "snapshot_id": snap["id"],
                "table_name": "observations",
                "columns": [
                    {"name": "station_id", "duckdb_type": "VARCHAR"},
                    {"name": "obs_date", "duckdb_type": "VARCHAR"},
                    {"name": "element", "duckdb_type": "VARCHAR"},
                    {"name": "value", "duckdb_type": "DOUBLE"},
                    {"name": "qflag", "duckdb_type": "VARCHAR"},
                ],
                "candidate_sql": (
                    "SELECT CAST(SUM(CASE WHEN value > 300 THEN 1 ELSE 0 END) AS DOUBLE) "
                    "/ NULLIF(COUNT(value), 0) AS frac FROM observations "
                    "WHERE element = 'TMAX' AND obs_date = '2024-07-15' AND value IS NOT NULL AND COALESCE(qflag,'') = ''"
                ),
                "oracle_kind": "ghcn_fraction_exceeding",
                "result_column": "frac",
                "units": "tenths_celsius",
                "target_date": "2024-07-15",
                "threshold_celsius": 30.0,
                "accepted_qflags": [""],
            },
        },
    ).json()
    assert client.post(f"/v1/contracts/{c_sql['id']}/approve", headers=hdr, json={"decision": "approved"}).status_code == 200

    # 2. Normal completed SQL run records full DAG plan execution trace + replays MATCH!
    r_ok = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"ok-{uuid4().hex[:8]}"},
        json={"contract_id": c_sql["id"], "local_only": True, "execute_sync": True},
    ).json()
    assert r_ok["result_status"] == "TESTED_SNAPSHOT"
    step_types = [s["task_type"] for s in r_ok["plan"]["execution"]]
    assert step_types == [
        "contract.validate",
        "shield.evaluate",
        "snapshot.load",
        "sql.verify_sandboxed",
        "critic.check_obligations",
        "evidence.validate",
        "trace.commit_lineage",
    ]
    claim_id = r_ok["claims"][0]["id"]
    ev_resp = client.get(f"/v1/claims/{claim_id}/evidence", headers=hdr).json()
    assert ev_resp["evidence"][0]["signature_status"] == "signed_verified"

    settings = get_settings()
    store = create_object_store(settings)
    with Session(app_engine) as db:
        rep = replay_run(db, settings=settings, store=store, tenant_id=UUID(ws_id), run_id=UUID(r_ok["id"]))
        assert rep.result == "MATCH"
        rep_bad = replay_run(
            db, settings=settings, store=store, tenant_id=UUID(ws_id), run_id=UUID(r_ok["id"]), expected_contract_hash="0" * 64
        )
        assert rep_bad.result == "MISMATCH"

    # 3. Binding mismatch & unknown key ID rejected in validate_check_result
    with Session(app_engine) as db:
        set_tenant_context(db, UUID(ws_id), owner)
        ev_id = UUID(ev_resp["evidence"][0]["id"])
        ev_obj = db.get(Evidence, ev_id)
        assert ev_obj is not None
        # Unknown key ID
        with pytest.raises(ValidationError) as unk:
            validate_check_result(
                db,
                tenant_id=UUID(ws_id),
                adapter="sql",
                result=CheckResult(
                    claim_id=UUID(claim_id),
                    status="TESTED_SNAPSHOT",
                    evidence_refs=[ev_id],
                    scope_ref=UUID(r_ok["claims"][0]["scope_ref"]),
                    engine_version=r_ok["claims"][0]["checker_version"],
                    reason_code="TEST",
                ),
                keyring={"other_kid": "z" * 40},
                require_signature=True,
            )
        assert unk.value.reason_code == "EVIDENCE_UNKNOWN_KEY_ID"

        # Tampered binding field (re-signed with valid key, wrong contract_id)
        forged = dict(ev_obj.payload_json)
        forged_binding = dict(forged["binding"])
        forged_binding["contract_id"] = str(uuid4())
        forged["binding"] = forged_binding
        ev_obj.payload_json = forged
        ev_obj.content_hash = sha256_canonical(forged)
        ring = settings.parse_signing_keyring()
        kid = ev_obj.signing_key_id or "v1"
        ev_obj.manifest_signature = sign_manifest(ring[kid], forged)
        db.flush()
        with pytest.raises(ValidationError) as berr:
            validate_check_result(
                db,
                tenant_id=UUID(ws_id),
                adapter="sql",
                result=CheckResult(
                    claim_id=UUID(claim_id),
                    status="TESTED_SNAPSHOT",
                    evidence_refs=[ev_id],
                    scope_ref=UUID(r_ok["claims"][0]["scope_ref"]),
                    engine_version=r_ok["claims"][0]["checker_version"],
                    reason_code="TEST",
                ),
                keyring=ring,
                require_signature=True,
                expected_binding=ev_resp["evidence"][0]["payload"]["binding"],
            )
        assert berr.value.reason_code == "EVIDENCE_BINDING_MISMATCH"
        db.rollback()

    # 4. Snapshot rejected MID-RUN (after prepare, before finalize) -> rejected cleanly!
    r_mid = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"mid-{uuid4().hex[:8]}"},
        json={"contract_id": c_sql["id"], "local_only": True, "execute_sync": False},
    ).json()
    with Session(app_engine) as db:
        set_tenant_context(db, UUID(ws_id), "worker:mid")
        _, prepared = prepare_run_execution(db, settings=settings, store=store, run_id=UUID(r_mid["id"]))
        assert prepared is not None
        db.commit()
    outcome = compute_run_verification(prepared, settings=settings)
    # Reject snapshot while run is active!
    assert client.post(f"/v1/snapshots/{snap['id']}/approve", headers=hdr, json={"decision": "rejected"}).status_code == 200
    with Session(app_engine) as db:
        set_tenant_context(db, UUID(ws_id), "worker:mid")
        finalized = finalize_run_execution(db, settings=settings, prepared=prepared, outcome=outcome)
        assert finalized.state == "REJECTED"
        assert finalized.blocking_reason == "SNAPSHOT_INVALIDATED_MID_RUN"
        db.commit()

    # 5. Missing storage object fails closed with NotFoundError!
    with pytest.raises(NotFoundError):
        store.get_bytes(f"tenants/{ws_id}/snapshots/00/{'0' * 64}.json")


def test_readyz_enforces_worker_heartbeat_when_required(test_db_urls: tuple[str, str]) -> None:
    os.environ["AXIARA_REQUIRE_ACTIVE_WORKER"] = "true"
    os.environ["AXIARA_WORKER_HEARTBEAT_MAX_AGE_SECONDS"] = "30"
    reset_settings_cache()
    reset_readiness_caches()
    try:
        # Remove any stale heartbeats from earlier tests
        eng = create_engine(test_db_urls[1], future=True)
        with Session(eng) as db:
            db.execute(text("DELETE FROM worker_heartbeats"))
            db.commit()
        eng.dispose()

        c = TestClient(create_app())
        r_down = c.get("/readyz")
        assert r_down.status_code == 503
        assert r_down.json()["workers"]["status"] == "no_active_workers"

        record_worker_heartbeat(worker_id="test-worker-live", active_tasks=0)
        r_up = c.get("/readyz")
        assert r_up.status_code == 200, r_up.text
        assert r_up.json()["workers"]["status"] == "ok"
    finally:
        os.environ.pop("AXIARA_REQUIRE_ACTIVE_WORKER", None)
        os.environ.pop("AXIARA_WORKER_HEARTBEAT_MAX_AGE_SECONDS", None)
        reset_settings_cache()
        reset_readiness_caches()


def test_concurrency_cap_and_queue_backpressure(test_db_urls: tuple[str, str]) -> None:
    os.environ["AXIARA_TENANT_MAX_QUEUED_RUNS"] = "2"
    reset_settings_cache()
    try:
        c = TestClient(create_app())
        owner = f"bp_{uuid4().hex[:6]}"
        ws = create_workspace_for(c, owner, f"bp-{uuid4().hex[:6]}", "Backpressure WS")
        ws_id = ws["id"]
        hdr = auth_headers(owner, ws_id)

        ct = c.post(
            "/v1/contracts",
            headers=hdr,
            json={
                "title": "BP test",
                "adapter": "algebra",
                "spec": {
                    "adapter": "algebra",
                    "variable": "x",
                    "parameters": [],
                    "predicate": "x = 1",
                    "domain_constraints": [],
                    "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "1"}],
                    "assumptions": ["x real"],
                },
            },
        ).json()
        assert c.post(f"/v1/contracts/{ct['id']}/approve", headers=hdr, json={"decision": "approved"}).status_code == 200

        r1 = c.post("/v1/runs", headers={**hdr, "Idempotency-Key": f"bp1-{uuid4().hex[:6]}"}, json={"contract_id": ct["id"], "execute_sync": False})
        r2 = c.post("/v1/runs", headers={**hdr, "Idempotency-Key": f"bp2-{uuid4().hex[:6]}"}, json={"contract_id": ct["id"], "execute_sync": False})
        r3 = c.post("/v1/runs", headers={**hdr, "Idempotency-Key": f"bp3-{uuid4().hex[:6]}"}, json={"contract_id": ct["id"], "execute_sync": False})
        assert r1.status_code == 202 and r2.status_code == 202
        assert r3.status_code == 429
        assert r3.json()["reason_code"] == "TENANT_QUEUE_FULL"

        # Per-tenant concurrency cap=1 blocks a 2nd simultaneous lease
        eng = create_engine(test_db_urls[1], future=True)
        try:
            with Session(eng) as db:
                set_tenant_context(db, UUID(ws_id), "w1")
                t1 = acquire_task_lease(db, tenant_id=UUID(ws_id), worker_id="w1", lease_seconds=60, max_tenant_concurrent=1)
                t2 = acquire_task_lease(db, tenant_id=UUID(ws_id), worker_id="w2", lease_seconds=60, max_tenant_concurrent=1)
                assert t1 is not None
                assert t2 is None
                db.rollback()
        finally:
            eng.dispose()
    finally:
        os.environ.pop("AXIARA_TENANT_MAX_QUEUED_RUNS", None)
        reset_settings_cache()


def test_reconcile_d1_to_pg_dry_run_and_apply(app_engine) -> None:
    ws_id = str(uuid4())
    conv_id = str(uuid4())
    msg_id = str(uuid4())
    run_id = str(uuid4())
    contract_id = str(uuid4())
    export = {
        "workspaces": [{"id": ws_id, "slug": f"leg-{uuid4().hex[:6]}", "name": "Legacy D1 WS", "created_by": "leg_user"}],
        "memberships": [{"tenant_id": ws_id, "user_id": "leg_user", "email": "l@example.test", "role": "owner"}],
        "privacy_policies": [{"tenant_id": ws_id, "version": 1, "allow_external_inference": 0, "allow_public_chat": 0, "allowed_classifications": '["public"]'}],
        "conversations": [{"id": conv_id, "tenant_id": ws_id, "user_id": "leg_user", "title": "Old chat"}],
        "conversation_messages": [{"id": msg_id, "tenant_id": ws_id, "conversation_id": conv_id, "seq": 1, "prompt": "x=1", "run_id": run_id, "response_json": '{"status":"PROVED_SCOPED"}'}],
        "verification_runs": [{"id": run_id, "tenant_id": ws_id, "contract_id": contract_id, "result_status": "PROVED_SCOPED", "content_hash": "a" * 64, "created_by": "leg_user"}],
    }
    with Session(app_engine) as db:
        dry = reconcile_export(db, export, apply=False)
        assert dry["mode"] == "dry_run"
        assert dry["counts"]["workspaces_inserted"] == 1
        assert dry["counts"]["legacy_runs_inserted"] == 1

    with Session(app_engine) as db:
        set_tenant_context(db, UUID(ws_id), "leg_user")
        assert db.get(Run, UUID(run_id)) is None  # dry-run wrote nothing!

    with Session(app_engine) as db:
        applied = reconcile_export(db, export, apply=True)
        db.commit()
        assert applied["counts"]["conflicts"] == 0

    with Session(app_engine) as db:
        set_tenant_context(db, UUID(ws_id), "leg_user")
        r = db.get(Run, UUID(run_id))
        assert r is not None
        assert r.origin_authority == "edge_d1_legacy"
        assert r.summary_json["read_only_legacy"] is True


def test_cross_process_node_bridge_to_live_fastapi_full_journey_and_revocation(test_db_urls: tuple[str, str]) -> None:
    """End-to-end staging-like stack: Node Worker bridge -> live uvicorn FastAPI (auth_mode=bridge) -> PG17 RLS -> Dynamic Worker."""
    _, app_url = test_db_urls
    port = _free_port()
    bridge_secret = "z" * 48
    bridge_kid = "staging-k1"
    bridge_issuer = "https://axiara-api.staging.test"
    bridge_aud = "axiara-python-api"

    env = {
        **os.environ,
        "AXIARA_ENV": "test",
        "AXIARA_AUTH_MODE": "bridge",
        "AXIARA_ENABLE_DEV_AUTH": "false",
        "AXIARA_DATABASE_URL": app_url,
        "AXIARA_BRIDGE_ISSUER": bridge_issuer,
        "AXIARA_BRIDGE_AUDIENCE": bridge_aud,
        "AXIARA_BRIDGE_ASSERTION_KEYS": json.dumps({bridge_kid: bridge_secret}),
        "AXIARA_BRIDGE_ACTIVE_KID": bridge_kid,
        "AXIARA_BRIDGE_REQUIRE_REQUEST_BINDING": "true",
        "AXIARA_OBJECT_STORE_DIR": os.environ["AXIARA_OBJECT_STORE_DIR"],
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "axiara.api.app:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        origin = f"http://127.0.0.1:{port}"
        ready = False
        for _ in range(50):
            try:
                if httpx.get(f"{origin}/healthz", timeout=1.0).status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        assert ready, f"uvicorn failed to start: {proc.stderr.read() if proc.poll() is not None else 'timeout'}"

        # Run real Node script invoking cloudflare/src/index.ts `handleWorkerRequest` in AUTHORITY_MODE=python!
        owner_id = f"e2e_own_{uuid4().hex[:6]}"
        analyst_id = f"e2e_ana_{uuid4().hex[:6]}"
        ws_slug = f"e2e-{uuid4().hex[:6]}"
        node_script = f"""
import assert from "node:assert/strict";
import {{ handleWorkerRequest }} from "./cloudflare/src/index.ts";

const env = {{
  AUTHORITY_MODE: "python",
  PYTHON_API_ORIGIN: "{origin}",
  BRIDGE_ASSERTION_SECRET: "{bridge_secret}",
  BRIDGE_ACTIVE_KID: "{bridge_kid}",
  BRIDGE_ISSUER: "{bridge_issuer}",
  BRIDGE_AUDIENCE: "{bridge_aud}",
  DB: {{
    prepare() {{ throw new Error("D1 MUST NOT BE TOUCHED IN PYTHON AUTHORITY MODE"); }},
    batch() {{ throw new Error("D1 MUST NOT BE TOUCHED IN PYTHON AUTHORITY MODE"); }},
  }},
}};
const asUser = (id) => async () => ({{ id, email: `${{id}}@example.test` }});
const call = (path, user, method = "GET", body = undefined, extraHeaders = {{}}) =>
  handleWorkerRequest(
    new Request(`https://axiara-api.staging.test${{path}}`, {{
      method,
      headers: {{
        Origin: "https://axiara-workspace.pages.dev",
        ...(body !== undefined ? {{ "Content-Type": "application/json" }} : {{}}),
        ...extraHeaders,
      }},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }}),
    env,
    undefined,
    {{ identityFn: asUser(user), allowInsecureOriginForTest: true }},
  );

// 1. Create NEW workspace in PostgreSQL (zero D1!)
const wsRes = await call("/v1/workspaces", "{owner_id}", "POST", {{ slug: "{ws_slug}", name: "Live E2E WS" }});
assert.equal(wsRes.status, 201, await wsRes.clone().text());
assert.equal(wsRes.headers.get("X-Axiara-Authority"), "python-api");
const ws = await wsRes.json();
const wsHdr = {{ "X-Workspace-Id": ws.id }};

// 2. Ask -> returns verified run + conversation
const askRes = await call("/v1/ask", "{owner_id}", "POST", {{
  prompt: "Verify (x^2 - a^2)/(x - a) = b with answer x = b - a",
  private_mode: true,
}}, wsHdr);
assert.equal(askRes.status, 200, await askRes.clone().text());
const ask = await askRes.json();
assert.equal(ask.outcome, "verified");
assert.equal(ask.status, "DISPROVED");

// 3. Open returned run -> inspect evidence -> export -> download -> reload conversation
const runRes = await call(`/v1/runs/${{ask.run_id}}`, "{owner_id}", "GET", undefined, wsHdr);
assert.equal(runRes.status, 200);
const run = await runRes.json();
const claimId = run.claims[0].id;

const evRes = await call(`/v1/claims/${{claimId}}/evidence`, "{owner_id}", "GET", undefined, wsHdr);
assert.equal(evRes.status, 200);
const ev = await evRes.json();
assert.equal(ev.evidence[0].signature_status, "signed_verified");

const expRes = await call(`/v1/runs/${{ask.run_id}}/exports`, "{owner_id}", "POST", {{ format: "json" }}, wsHdr);
assert.equal(expRes.status, 201);
const exp = await expRes.json();
const dlRes = await call(exp.download_url, "{owner_id}", "GET", undefined, wsHdr);
assert.equal(dlRes.status, 200);

const convRes = await call(`/v1/conversations/${{ask.conversation_id}}`, "{owner_id}", "GET", undefined, wsHdr);
assert.equal(convRes.status, 200);
const conv = await convRes.json();
assert.equal(conv.messages.length, 1);

// 4. Settings GET + PATCH work cleanly through Python (no D1!)
const setGet = await call("/v1/settings", "{owner_id}", "GET", undefined, wsHdr);
assert.equal(setGet.status, 200);
const setPatch = await call("/v1/settings", "{owner_id}", "PATCH", {{ name: "Renamed PG WS", llm_model: "deepseek-chat" }}, wsHdr);
assert.equal(setPatch.status, 200);
assert.equal((await setPatch.json()).workspace.name, "Renamed PG WS");

// 5. Enqueue async run on NEW workspace (for dynamic worker check after Node returns)
const ctRes = await call("/v1/contracts", "{owner_id}", "POST", {{
  title: "Async New WS",
  adapter: "algebra",
  spec: {{
    adapter: "algebra",
    variable: "x",
    parameters: [],
    predicate: "x = 7",
    domain_constraints: [],
    candidate_branches: [{{ guard: "true", kind: "expression", solution_expr: "7" }}],
    assumptions: ["x real"],
  }},
}}, wsHdr);
assert.equal(ctRes.status, 201);
const ct = await ctRes.json();
assert.equal((await call(`/v1/contracts/${{ct.id}}/approve`, "{owner_id}", "POST", {{ decision: "approved" }}, wsHdr)).status, 200);
const asyncRunRes = await call("/v1/runs", "{owner_id}", "POST", {{
  contract_id: ct.id,
  local_only: true,
  execute_sync: false,
}}, {{ ...wsHdr, "Idempotency-Key": "e2e-async-0001" }});
assert.equal(asyncRunRes.status, 202);
const asyncRun = await asyncRunRes.json();
assert.equal(asyncRun.state, "QUEUED");

// 6. Add analyst -> analyst reads run & SSE stream -> revoke analyst -> IMMEDIATE 403 on EVERY endpoint & stream!
assert.equal((await call(`/v1/workspaces/${{ws.id}}/memberships`, "{owner_id}", "POST", {{
  user_id: "{analyst_id}",
  email: "ana@example.test",
  role: "analyst",
}}, wsHdr)).status, 201);
assert.equal((await call(`/v1/runs/${{ask.run_id}}`, "{analyst_id}", "GET", undefined, wsHdr)).status, 200);
assert.equal((await call(`/v1/runs/${{ask.run_id}}/events`, "{analyst_id}", "GET", undefined, wsHdr)).status, 200);

assert.equal((await call(`/v1/workspaces/${{ws.id}}/memberships/{analyst_id}`, "{owner_id}", "DELETE", undefined, wsHdr)).status, 200);
for (const path of [
  `/v1/runs`,
  `/v1/runs/${{ask.run_id}}`,
  `/v1/runs/${{ask.run_id}}/events`,
  `/v1/claims/${{claimId}}/evidence`,
  `/v1/conversations`,
  `/v1/privacy/policy`,
  `/v1/settings`,
  exp.download_url,
]) {{
  const denied = await call(path, "{analyst_id}", "GET", undefined, wsHdr);
  assert.equal(denied.status, 403, `revoked analyst MUST be denied 403 on ${{path}}, got ${{denied.status}}`);
}}
console.log(JSON.stringify({{ workspace_id: ws.id, async_run_id: asyncRun.id }}));
"""
        node_res = subprocess.run(
            ["node", "--input-type=module", "-e", node_script],
            cwd=str(Path(__file__).resolve().parents[2]),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert node_res.returncode == 0, f"Node E2E failed:\nSTDOUT:{node_res.stdout}\nSTDERR:{node_res.stderr}"
        out = json.loads(node_res.stdout.strip().splitlines()[-1])

        # 7. Dynamic NOBYPASSRLS worker (tenant_ids=None -> axiara_active_work_tenants!) picks up NEW workspace job!
        done = run_worker_once(tenant_ids=None, worker_id="e2e-dynamic-worker")
        assert done >= 1
        with Session(create_engine(app_url, future=True)) as db:
            set_tenant_context(db, UUID(out["workspace_id"]), owner_id)
            async_run = db.get(Run, UUID(out["async_run_id"]))
            assert async_run is not None
            assert async_run.state == "COMPLETED"
            assert async_run.result_status == "PROVED_SCOPED"
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
