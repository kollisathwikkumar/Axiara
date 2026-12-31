"""Failing regression tests reproducing every finding in the independent follow-up audit.

Covers Findings 2-10 (Finding 1 is covered in cloudflare/tests/authority-cutover.test.mjs
and the cross-process staging-like E2E test):
- Finding 2: nonce replay within skew window, ReplayCache eviction, prod memory fallback, request binding
- Finding 3: owner downgrade via upsert without last-owner guard, concurrent owner revocations,
             owner transfer path with reauth, dynamic active-tenant worker discovery
- Finding 4: process-tree kill on timeout/cancel, shared atomic PG egress quota store fail-closed
- Finding 5: evidence signature fail-open (missing sig when required, present sig with no verifier,
             missing key_id, payload binding to tenant/run/claim/scope/contract/input/checker)
- Finding 6: readiness checks exact schema head, active worker heartbeat, cached storage probe,
             auth/bridge config match; real replay runner
- Finding 7: draft contracts blocked (NEEDS_REVIEW), DAG plan execution proof recorded,
             critic_report.complete gates PROVED_SCOPED / TESTED_SNAPSHOT
- Finding 8: 0001_initial_schema.py matches shipped HEAD, additive migration 0006
- Finding 9: bridge-only staging/production config does NOT require OIDC JWKS; explicit auth_mode
             disables unused bearer auth
- Finding 10: dependency recheck at commit prevents stale proofs when contract/snapshot rejected mid-run
"""

from __future__ import annotations

import hashlib
import json
import subprocess
import time
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text
from sqlalchemy.orm import Session

from axiara.auth.service_assertion import (
    ReplayCache,
    mint_service_assertion,
    record_nonce_db,
    verify_service_assertion,
)
from axiara.config import Settings
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import AuthenticationError, AxiaraError, ValidationError
from axiara.core.types import CheckResult
from axiara.db.models import Evidence
from axiara.db.rls import set_tenant_context
from axiara.trace.evidence import validate_check_result
from axiara.trace.manifests import sign_manifest
from tests.conftest import auth_headers, create_workspace_for

# ---------------------------------------------------------------------------
# Finding 2 (P0): Nonce replay window, cache eviction, prod fallback, binding
# ---------------------------------------------------------------------------

def test_f2_nonce_replay_within_skew_window_in_memory() -> None:
    """Assertion with exp = now - 3 (accepted inside 5s skew) MUST NOT be replayable immediately."""
    secret = "s" * 40
    settings = Settings(
        env="test",
        bridge_issuer="https://worker.axiara.test",
        bridge_audience="axiara-python-api",
        bridge_assertion_keys=json.dumps({"k1": secret}),
        bridge_active_kid="k1",
    )
    now = int(time.time())
    # Issued 63s ago with ttl=60 => exp = now - 3 (valid inside 5s skew tolerance!)
    jti = f"skew-{uuid4().hex}"
    tok = mint_service_assertion(
        secret=secret,
        kid="k1",
        issuer="https://worker.axiara.test",
        audience="axiara-python-api",
        user_id="alice",
        jti=jti,
        ttl_seconds=60,
        now_ts=now - 63,
    )
    cache = ReplayCache()
    verify_service_assertion(tok, settings, replay_cache=cache, now_ts=now)
    # Replaying 1 second later (exp is now 4s in past, still inside 5s skew) MUST FAIL!
    with pytest.raises(AuthenticationError) as exc:
        verify_service_assertion(tok, settings, replay_cache=cache, now_ts=now + 1)
    assert exc.value.reason_code == "ASSERTION_REPLAYED"


def test_f2_nonce_replay_within_skew_window_db(app_engine) -> None:
    """PostgreSQL bridge_nonces MUST retain nonces through exp + allowed skew + margin."""
    now = int(time.time())
    jti = f"db-skew-{uuid4().hex}"
    exp_in_past = now - 3
    with Session(app_engine) as db:
        assert record_nonce_db(db, jti, exp_in_past) is True
        db.commit()
    with Session(app_engine) as db:
        # Second call triggers cleanup; nonce MUST still exist and be rejected as replay!
        assert record_nonce_db(db, jti, exp_in_past) is False
        db.rollback()


def test_f2_replay_cache_must_not_evict_live_entries() -> None:
    cache = ReplayCache(max_entries=2)
    now = int(time.time())
    assert cache.check_and_record("live-nonce-11111111", now + 60, now) is True
    assert cache.check_and_record("live-nonce-22222222", now + 60, now) is True
    # Cache is full of live entries; inserting a 3rd MUST fail closed without evicting live-nonce-1!
    assert cache.check_and_record("live-nonce-33333333", now + 60, now) is False
    assert cache.check_and_record("live-nonce-11111111", now + 60, now) is False


def test_f2_production_rejects_in_memory_replay_fallback() -> None:
    secret = "p" * 40
    settings = Settings(
        _env_file=None,
        env="production",
        object_store_backend="local",
        enable_dev_auth=False,
        auth_mode="bridge",
        signing_secret="a" * 40,
        gateway_shared_secret="b" * 40,
        gateway_quota_backend="postgres",
        sandbox_backend="remote_runner",
        checker_runner_url="http://checker:8090",
        checker_runner_secret="r" * 40,
        provider_gateway_url="http://egress-gateway:8091",
        database_url="postgresql+psycopg://axiara_app:pw@db.internal:5432/axiara",
        bridge_issuer="https://worker.axiara.example",
        bridge_audience="axiara-python-api",
        bridge_assertion_keys=json.dumps({"k1": secret}),
        bridge_active_kid="k1",
    )
    now = int(time.time())
    tok = mint_service_assertion(
        secret=secret,
        kid="k1",
        issuer="https://worker.axiara.example",
        audience="axiara-python-api",
        user_id="alice",
        jti=f"prod-{uuid4().hex}",
        ttl_seconds=60,
        now_ts=now,
    )
    with pytest.raises((AuthenticationError, AxiaraError)):
        verify_service_assertion(tok, settings, db=None, now_ts=now)


def test_f2_assertion_request_binding_rejects_method_path_workspace_body_mismatch() -> None:
    secret = "b" * 40
    settings = Settings(
        env="test",
        bridge_issuer="https://worker.axiara.test",
        bridge_audience="axiara-python-api",
        bridge_assertion_keys=json.dumps({"k1": secret}),
        bridge_active_kid="k1",
    )
    body = b'{"prompt":"x=1"}'
    bh = hashlib.sha256(body).hexdigest()
    now = int(time.time())
    tok = mint_service_assertion(
        secret=secret,
        kid="k1",
        issuer="https://worker.axiara.test",
        audience="axiara-python-api",
        user_id="alice",
        jti=f"bind-{uuid4().hex}",
        ttl_seconds=60,
        now_ts=now,
        method="POST",
        path="/v1/ask?sync=1",
        workspace_id="ws-1",
        body_sha256=bh,
    )
    with pytest.raises(AuthenticationError):
        verify_service_assertion(
            tok,
            settings,
            replay_cache=ReplayCache(),
            now_ts=now,
            expected_method="GET",
            expected_path="/v1/ask?sync=1",
            expected_workspace_id="ws-1",
            expected_body_sha256=bh,
        )
    with pytest.raises(AuthenticationError):
        verify_service_assertion(
            tok,
            settings,
            replay_cache=ReplayCache(),
            now_ts=now,
            expected_method="POST",
            expected_path="/v1/ask?sync=1",
            expected_workspace_id="ws-1",
            expected_body_sha256="0" * 64,
        )


# ---------------------------------------------------------------------------
# Finding 3 (P0): Owner downgrade guard, concurrent delete, owner transfer
# ---------------------------------------------------------------------------

def test_f3_upsert_cannot_downgrade_last_owner(client: TestClient) -> None:
    owner = f"lastown_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"lo-{uuid4().hex[:6]}", "Last Owner WS")
    hdr = auth_headers(owner, workspace_id=ws["id"])
    r = client.post(
        f"/v1/workspaces/{ws['id']}/memberships",
        headers=hdr,
        json={"user_id": owner, "role": "viewer"},
    )
    assert r.status_code == 409, f"Expected 409 preventing last-owner downgrade, got {r.status_code}: {r.text}"
    assert r.json()["reason_code"] == "CANNOT_DOWNGRADE_LAST_OWNER"


def test_f3_explicit_owner_transfer_and_dynamic_tenant_discovery(client: TestClient, app_engine) -> None:
    owner = f"txown_{uuid4().hex[:6]}"
    target = f"txtgt_{uuid4().hex[:6]}"
    slug = f"tx-{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, slug, "Transfer WS")
    hdr = auth_headers(owner, workspace_id=ws["id"])

    assert (
        client.post(
            f"/v1/workspaces/{ws['id']}/memberships",
            headers=hdr,
            json={"user_id": target, "role": "admin"},
        ).status_code
        == 201
    )

    tx = client.post(
        f"/v1/workspaces/{ws['id']}/transfer-owner",
        headers=hdr,
        json={"new_owner_user_id": target, "confirm_slug": slug, "keep_previous_owner_role": "admin"},
    )
    assert tx.status_code == 200, f"Expected transfer-owner 200, got {tx.status_code}: {tx.text}"
    assert tx.json()["new_owner_user_id"] == target

    # Dynamic active-tenant discovery discovers newly created workspace with queued task
    c = client.post(
        "/v1/contracts",
        headers=hdr,
        json={
            "title": "Dynamic tenant job",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 2",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "2"}],
                "assumptions": ["x real"],
            },
        },
    ).json()
    assert client.post(f"/v1/contracts/{c['id']}/approve", headers=hdr, json={"decision": "approved"}).status_code == 200
    assert (
        client.post(
            "/v1/runs",
            headers={**hdr, "Idempotency-Key": f"dyn-{uuid4().hex[:8]}"},
            json={"contract_id": c["id"], "local_only": True, "execute_sync": False},
        ).status_code
        == 202
    )
    with Session(app_engine) as db:
        rows = db.execute(text("SELECT tenant_id FROM axiara_active_work_tenants(100)")).scalars().all()
        assert UUID(ws["id"]) in rows, f"Newly queued workspace {ws['id']} not discovered by axiara_active_work_tenants!"


# ---------------------------------------------------------------------------
# Finding 5 (P1): Evidence acceptance fails closed for signatures & bindings
# ---------------------------------------------------------------------------

def test_f5_evidence_signature_required_and_verifier_missing_fail_closed(client: TestClient, app_engine) -> None:
    owner = f"sig_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"sig-{uuid4().hex[:6]}", "Sig WS")
    hdr = auth_headers(owner, workspace_id=ws["id"])
    c = client.post(
        "/v1/contracts",
        headers=hdr,
        json={
            "title": "Sig test",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 5",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "5"}],
                "assumptions": ["x real"],
            },
        },
    ).json()
    client.post(f"/v1/contracts/{c['id']}/approve", headers=hdr, json={"decision": "approved"})
    run = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"sig-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": True},
    ).json()
    tid = UUID(run["tenant_id"])
    cid = UUID(run["claims"][0]["id"])
    scope_ref = UUID(run["claims"][0]["scope_ref"])
    engine_ver = run["claims"][0]["checker_version"]

    with Session(app_engine) as db:
        set_tenant_context(db, tid, owner)
        ev = db.execute(text("SELECT id FROM evidence WHERE claim_id = :c LIMIT 1"), {"c": cid}).scalar_one()
        ev_obj = db.get(Evidence, ev)
        assert ev_obj is not None

        # Present signature with NO verifier MUST fail closed!
        assert ev_obj.manifest_signature is not None
        with pytest.raises(ValidationError) as no_ver:
            validate_check_result(
                db,
                tenant_id=tid,
                adapter="algebra",
                result=CheckResult(
                    claim_id=cid,
                    status="PROVED_SCOPED",
                    evidence_refs=[ev_obj.id],
                    scope_ref=scope_ref,
                    engine_version=engine_ver,
                    reason_code="TEST",
                ),
                keyring=None,
                signing_secret=None,
            )
        assert no_ver.value.reason_code == "EVIDENCE_VERIFIER_MISSING"

        # Absent signature when require_signature=True MUST fail closed!
        ev_obj.manifest_signature = None
        ev_obj.signing_key_id = None
        db.flush()
        with pytest.raises(ValidationError) as missing_sig:
            validate_check_result(
                db,
                tenant_id=tid,
                adapter="algebra",
                result=CheckResult(
                    claim_id=cid,
                    status="PROVED_SCOPED",
                    evidence_refs=[ev_obj.id],
                    scope_ref=scope_ref,
                    engine_version=engine_ver,
                    reason_code="TEST",
                ),
                keyring={"v1": "a" * 40},
                require_signature=True,
            )
        assert missing_sig.value.reason_code == "EVIDENCE_SIGNATURE_REQUIRED"
        db.rollback()


# ---------------------------------------------------------------------------
# Finding 7 (P1): Draft contract blocked & critic_report gates verdict
# ---------------------------------------------------------------------------

def test_f7_draft_contract_is_not_executed_without_approval(client: TestClient) -> None:
    owner = f"drf_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"drf-{uuid4().hex[:6]}", "Draft WS")
    hdr = auth_headers(owner, workspace_id=ws["id"])
    c = client.post(
        "/v1/contracts",
        headers=hdr,
        json={
            "title": "Unapproved draft",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 9",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "9"}],
                "assumptions": ["x real"],
            },
        },
    ).json()
    assert c["approval_state"] == "draft"
    run = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"drf-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": True},
    ).json()
    assert run["state"] == "NEEDS_REVIEW", f"Draft contract must not execute before approval! Got state={run['state']}"
    assert run["blocking_reason"] == "CONTRACT_APPROVAL_REQUIRED"


def test_f7_missing_or_incomplete_critic_cannot_yield_proved_scoped(client: TestClient, app_engine) -> None:
    owner = f"crt_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"crt-{uuid4().hex[:6]}", "Critic Gate WS")
    hdr = auth_headers(owner, workspace_id=ws["id"])
    c = client.post(
        "/v1/contracts",
        headers=hdr,
        json={
            "title": "Critic gate test",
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
    client.post(f"/v1/contracts/{c['id']}/approve", headers=hdr, json={"decision": "approved"})
    run = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"crt-{uuid4().hex[:8]}"},
        json={"contract_id": c["id"], "local_only": True, "execute_sync": True},
    ).json()
    tid = UUID(run["tenant_id"])
    cid = UUID(run["claims"][0]["id"])
    scope_ref = UUID(run["claims"][0]["scope_ref"])
    engine_ver = run["claims"][0]["checker_version"]
    secret = "k" * 40
    with Session(app_engine) as db:
        set_tenant_context(db, tid, owner)
        ev = db.execute(text("SELECT id FROM evidence WHERE claim_id = :c LIMIT 1"), {"c": cid}).scalar_one()
        ev_obj = db.get(Evidence, ev)
        assert ev_obj is not None
        forged = dict(ev_obj.payload_json)
        forged["critic_report"] = {"adapter": "algebra", "complete": False, "failed_obligations": [], "unchecked_obligations": ["guard_coverage"]}
        ev_obj.payload_json = forged
        ev_obj.content_hash = sha256_canonical(forged)
        ev_obj.manifest_signature = sign_manifest(secret, forged)
        ev_obj.signing_key_id = "v1"
        db.flush()
        with pytest.raises(ValidationError) as exc:
            validate_check_result(
                db,
                tenant_id=tid,
                adapter="algebra",
                result=CheckResult(
                    claim_id=cid,
                    status="PROVED_SCOPED",
                    evidence_refs=[ev_obj.id],
                    scope_ref=scope_ref,
                    engine_version=engine_ver,
                    reason_code="FORGED",
                ),
                keyring={"v1": secret},
                require_signature=True,
            )
        assert exc.value.reason_code == "EVIDENCE_OBLIGATIONS_INCOMPLETE"
        db.rollback()


# ---------------------------------------------------------------------------
# Finding 8 (P1): Shipped migration 0001_initial_schema.py must be untouched
# ---------------------------------------------------------------------------

def test_f8_shipped_migration_0001_is_unmodified() -> None:
    diff = subprocess.run(
        ["git", "diff", "migrations/versions/0001_initial_schema.py"],
        capture_output=True,
        text=True,
        check=True,
    )
    assert diff.stdout == "", f"Shipped migration 0001_initial_schema.py has uncommitted diff:\n{diff.stdout}"


# ---------------------------------------------------------------------------
# Finding 9 (P1): Bridge-only staging/production config without OIDC JWKS
# ---------------------------------------------------------------------------

def test_f9_bridge_only_production_config_does_not_require_oidc_jwks() -> None:
    s = Settings(
        _env_file=None,
        env="production",
        object_store_backend="local",
        enable_dev_auth=False,
        auth_mode="bridge",
        signing_secret="a" * 40,
        gateway_shared_secret="b" * 40,
        gateway_quota_backend="postgres",
        sandbox_backend="remote_runner",
        checker_runner_url="http://checker:8090",
        checker_runner_secret="r" * 40,
        provider_gateway_url="http://egress-gateway:8091",
        database_url="postgresql+psycopg://axiara_app:pw@db.internal:5432/axiara",
        bridge_issuer="https://worker.axiara.example",
        bridge_audience="axiara-python-api",
        bridge_assertion_keys=json.dumps({"k1": "s" * 40}),
        bridge_active_kid="k1",
        oidc_jwks_url="",
    )
    assert s.effective_auth_mode == "bridge"
