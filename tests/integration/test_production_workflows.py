"""Integration tests on PostgreSQL 17 + FORCE RLS for bridge assertions, memberships, planner, revisions, exports, and readiness."""

from __future__ import annotations

import json
import os
import time
from uuid import uuid4

from fastapi.testclient import TestClient

from axiara.api.app import create_app
from axiara.auth.service_assertion import mint_service_assertion
from axiara.config import reset_settings_cache
from tests.conftest import auth_headers, create_workspace_for


def test_readyz_reports_schema_queue_and_storage(client: TestClient) -> None:
    resp = client.get("/readyz")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["status"] == "ready"
    assert body["database"] == "ok"
    assert body["db_role"] == "least_privilege"
    assert body["queue"]["status"] == "ok"
    assert body["storage"] == "ok"
    assert body["schema_version"] == "0006_production_hardening"
    assert body["schema_status"] == "ok"


def test_signed_service_assertion_db_replay_and_membership_revocation(test_db_urls: tuple[str, str]) -> None:
    secret = "s" * 40
    os.environ["AXIARA_BRIDGE_ISSUER"] = "https://worker.axiara.test"
    os.environ["AXIARA_BRIDGE_AUDIENCE"] = "axiara-python-api"
    os.environ["AXIARA_BRIDGE_ASSERTION_KEYS"] = json.dumps({"b1": secret})
    os.environ["AXIARA_BRIDGE_ACTIVE_KID"] = "b1"
    reset_settings_cache()
    try:
        app = create_app()
        client = TestClient(app)

        ws = create_workspace_for(client, "bridge_owner", f"bridge-{uuid4().hex[:6]}", "Bridge WS")
        ws_id = ws["id"]

        # Unsigned forged identity headers fail closed
        forged = client.get(
            "/v1/workspaces",
            headers={"X-User-Id": "bridge_owner", "X-Workspace-Id": ws_id, "X-Role": "owner"},
        )
        assert forged.status_code == 401

        # Fresh signed assertion succeeds
        now = int(time.time())
        jti = f"jti-{uuid4().hex}"
        assertion = mint_service_assertion(
            secret=secret,
            kid="b1",
            issuer="https://worker.axiara.test",
            audience="axiara-python-api",
            user_id="bridge_owner",
            email="owner@example.test",
            jti=jti,
            ttl_seconds=60,
            now_ts=now,
        )
        ok = client.get(
            "/v1/workspaces",
            headers={"X-Axiara-Assertion": assertion},
        )
        assert ok.status_code == 200, ok.text
        assert any(w["id"] == ws_id for w in ok.json()["workspaces"])

        # Replaying the exact same assertion fails closed (PostgreSQL `bridge_nonces`)
        replay = client.get(
            "/v1/workspaces",
            headers={"X-Axiara-Assertion": assertion},
        )
        assert replay.status_code == 401
        assert replay.json()["reason_code"] == "ASSERTION_REPLAYED"

        # Add analyst membership, list it, verify analyst cannot list/revoke, then revoke
        added = client.post(
            f"/v1/workspaces/{ws_id}/memberships",
            headers=auth_headers("bridge_owner", ws_id),
            json={"user_id": "bridge_analyst", "email": "a@example.test", "role": "analyst"},
        )
        assert added.status_code == 201

        listed = client.get(
            f"/v1/workspaces/{ws_id}/memberships",
            headers=auth_headers("bridge_owner", ws_id),
        )
        assert listed.status_code == 200
        assert {m["user_id"] for m in listed.json()["memberships"]} == {"bridge_owner", "bridge_analyst"}

        # Last-owner revocation is refused
        last_owner = client.delete(
            f"/v1/workspaces/{ws_id}/memberships/bridge_owner",
            headers=auth_headers("bridge_owner", ws_id),
        )
        assert last_owner.status_code == 409
        assert last_owner.json()["reason_code"] == "CANNOT_REVOKE_LAST_OWNER"

        # Analyst cannot revoke or list memberships
        assert (
            client.get(
                f"/v1/workspaces/{ws_id}/memberships",
                headers=auth_headers("bridge_analyst", ws_id),
            ).status_code
            == 403
        )

        # Owner revokes analyst; analyst immediately loses workspace access
        revoked = client.delete(
            f"/v1/workspaces/{ws_id}/memberships/bridge_analyst",
            headers=auth_headers("bridge_owner", ws_id),
        )
        assert revoked.status_code == 200
        assert revoked.json()["deleted"] is True

        lost = client.get(
            "/v1/runs",
            headers=auth_headers("bridge_analyst", ws_id),
        )
        assert lost.status_code == 403
    finally:
        for k in (
            "AXIARA_BRIDGE_ISSUER",
            "AXIARA_BRIDGE_AUDIENCE",
            "AXIARA_BRIDGE_ASSERTION_KEYS",
            "AXIARA_BRIDGE_ACTIVE_KID",
        ):
            os.environ.pop(k, None)
        reset_settings_cache()


def test_plan_critic_repair_loop_guard_contract_versions_and_export_history(client: TestClient) -> None:
    ws = create_workspace_for(client, "wf_owner", f"wf-{uuid4().hex[:6]}", "Workflow WS")
    ws_id = ws["id"]
    hdr = auth_headers("wf_owner", ws_id)

    # 1. Source registration & GET /v1/sources/{id}
    src = client.post(
        "/v1/sources",
        headers=hdr,
        json={
            "slug": f"noaa-{uuid4().hex[:6]}",
            "name": "GHCN Test Station",
            "connector_id": "noaa_ghcn_daily",
            "owner": "climate-ops",
            "license": "public-domain",
            "access_scope": "public",
            "origin_kind": "test_synthetic",
        },
    )
    assert src.status_code == 201
    src_id = src.json()["id"]
    assert client.get(f"/v1/sources/{src_id}", headers=hdr).status_code == 200

    # 2. Create & approve algebra contract with unguarded answer -> DISPROVED
    bad_spec = {
        "adapter": "algebra",
        "variable": "x",
        "parameters": ["a", "b"],
        "predicate": "(x^2 - a^2) / (x - a) = b",
        "domain_constraints": ["a = a"],
        "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "b - a"}],
        "assumptions": ["x, a, b are real"],
    }
    c1 = client.post(
        "/v1/contracts",
        headers=hdr,
        json={"title": "Rational eq", "adapter": "algebra", "spec": bad_spec, "classification": "public"},
    )
    assert c1.status_code == 201
    c1_id = c1.json()["id"]
    assert client.post(f"/v1/contracts/{c1_id}/approve", headers=hdr, json={"decision": "approved"}).status_code == 200

    r1 = client.post(
        "/v1/runs",
        headers={**hdr, "Idempotency-Key": f"idem-{uuid4().hex}"},
        json={"contract_id": c1_id, "local_only": True, "execute_sync": True},
    )
    assert r1.status_code == 202, r1.text
    r1_body = r1.json()
    assert r1_body["result_status"] == "DISPROVED"
    assert r1_body["plan"]["planner_version"] == "axiara-planner-v1"
    assert len(r1_body["plan"]["plan_hash"]) == 64

    # 3. Repeated-candidate-hash revision is rejected (409)
    dup_rev = client.post(
        f"/v1/runs/{r1_body['id']}/revisions",
        headers={**hdr, "Idempotency-Key": f"idem-{uuid4().hex}"},
        json={"change_summary": "Same bad candidate", "revised_spec": bad_spec, "execute_sync": True},
    )
    assert dup_rev.status_code == 409
    assert dup_rev.json()["reason_code"] == "REPEATED_REPAIR_CANDIDATE"

    # 4. Guarded repair creates contract v2 and new run -> approve & run -> PROVED_SCOPED
    fixed_spec = {
        **bad_spec,
        "candidate_branches": [
            {"guard": "b != 2*a", "kind": "expression", "solution_expr": "b - a"},
            {"guard": "b = 2*a", "kind": "none", "solution_expr": None},
        ],
    }
    r2 = client.post(
        f"/v1/runs/{r1_body['id']}/revisions",
        headers={**hdr, "Idempotency-Key": f"idem-{uuid4().hex}"},
        json={
            "change_summary": "Added guard b != 2*a",
            "revised_spec": fixed_spec,
            "local_only": True,
            "execute_sync": True,
            "approve_revision": True,
        },
    )
    assert r2.status_code == 201, r2.text
    r2_body = r2.json()
    assert r2_body["parent_run_id"] == r1_body["id"]
    assert r2_body["change_summary"] == "Added guard b != 2*a"
    assert r2_body["result_status"] == "PROVED_SCOPED"
    assert r2_body["summary"]["critic_complete"] is True

    # 5. Contract version chain lists both v1 and v2
    vers = client.get(f"/v1/contracts/{r2_body['contract_id']}/versions", headers=hdr)
    assert vers.status_code == 200
    assert [v["version"] for v in vers.json()["versions"]] == [1, 2]

    # 6. Export report versions persist and list cleanly
    e1 = client.post(f"/v1/runs/{r2_body['id']}/exports", headers=hdr, json={"format": "markdown"})
    e2 = client.post(f"/v1/runs/{r2_body['id']}/exports", headers=hdr, json={"format": "json"})
    assert e1.status_code == 201 and e2.status_code == 201
    assert e1.json()["signing_key_id"] == "v1"
    listed_exp = client.get(f"/v1/runs/{r2_body['id']}/exports", headers=hdr)
    assert listed_exp.status_code == 200
    assert {e["format"] for e in listed_exp.json()["exports"]} == {"markdown", "json"}

    # Download via freshly minted URL
    dl = client.get(listed_exp.json()["exports"][0]["download_url"], headers=hdr)
    assert dl.status_code == 200

    # 7. Rejecting contract v1 invalidates downstream claim/evidence derived from v1
    rej = client.post(f"/v1/contracts/{c1_id}/approve", headers=hdr, json={"decision": "rejected"})
    assert rej.status_code == 200
    assert rej.json()["downstream_invalidated"]["claims_invalidated"] >= 1
    r1_claim_id = r1_body["claims"][0]["id"]
    ev_r1 = client.get(f"/v1/claims/{r1_claim_id}/evidence", headers=hdr).json()
    assert ev_r1["claim"]["is_stale"] is True
