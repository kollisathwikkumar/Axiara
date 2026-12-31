"""End-to-end API integration tests against real PostgreSQL 17 + RLS."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from tests.conftest import auth_headers, create_workspace_for


def test_health_ready_meta(client: TestClient) -> None:
    assert client.get("/healthz").json()["status"] == "ok"
    assert client.get("/readyz").json()["database"] == "ok"
    meta = client.get("/v1/meta").json()
    assert meta["product"] == "Axiara"
    assert meta["components"]["ai_engine"]["name"] == "Axiara Reason"
    assert meta["components"]["ai_engine"]["mode"] == "local_only"


def test_algebra_full_lifecycle_disprove_repair_export_sse(client: TestClient) -> None:
    owner = f"owner_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"alg-{uuid4().hex[:6]}", "Algebra Lab")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    # 1. Create algebra contract with unguarded (buggy) solution
    c_resp = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "Rational equation unguarded",
            "adapter": "algebra",
            "classification": "public",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": ["a", "b"],
                "predicate": "(x^2 - a^2) / (x - a) = b",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "b - a"}],
                "assumptions": ["real numbers"],
            },
        },
    )
    assert c_resp.status_code == 201, c_resp.text
    contract = c_resp.json()
    # Parameter domain unspecified -> auto-flagged needs_review!
    assert contract["approval_state"] == "needs_review"

    # 2. Submit run before approval -> lands in NEEDS_REVIEW (not silently executed!)
    r_wait = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": contract["id"], "local_only": True, "execute_sync": True},
    )
    assert r_wait.status_code == 202
    assert r_wait.json()["state"] == "NEEDS_REVIEW"

    # 3. Approve contract explicitly
    app_resp = client.post(f"/v1/contracts/{contract['id']}/approve", headers=hdrs, json={"decision": "approved"})
    assert app_resp.status_code == 200
    assert app_resp.json()["approval_state"] == "approved"

    # 4. Run again -> COMPLETED execution, DISPROVED verification status!
    r_resp = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": contract["id"], "local_only": True, "execute_sync": True},
    )
    assert r_resp.status_code == 202
    run_data = r_resp.json()
    assert run_data["state"] == "COMPLETED"
    assert run_data["result_status"] == "DISPROVED"
    claim_id = run_data["claims"][0]["id"]

    # 5. Evidence explorer shows verified witness
    ev_resp = client.get(f"/v1/claims/{claim_id}/evidence", headers=hdrs)
    assert ev_resp.status_code == 200
    ev = ev_resp.json()
    assert ev["claim"]["status"] == "DISPROVED"
    assert ev["evidence"][0]["manifest_signature"] is not None

    # 6. SSE durable replay + Last-Event-ID cursor
    sse_full = client.get(f"/v1/runs/{run_data['id']}/events", headers=hdrs)
    assert sse_full.status_code == 200
    assert "text/event-stream" in sse_full.headers["content-type"]
    assert "id: 1" in sse_full.text
    assert "run.completed" in sse_full.text

    sse_replay = client.get(f"/v1/runs/{run_data['id']}/events", headers={**hdrs, "Last-Event-ID": "2"})
    assert "id: 1" not in sse_replay.text
    assert "id: 2" not in sse_replay.text

    # 7. Submit revision with repaired guarded branches -> approve -> verify PROVED_SCOPED!
    rev_resp = client.post(
        f"/v1/runs/{run_data['id']}/revisions",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={
            "revised_spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": ["a", "b"],
                "predicate": "(x^2 - a^2) / (x - a) = b",
                "domain_constraints": ["a = a"],
                "candidate_branches": [
                    {"guard": "b != 2*a", "kind": "expression", "solution_expr": "b - a"},
                    {"guard": "b = 2*a", "kind": "none"},
                ],
                "assumptions": ["real numbers, x != a"],
            },
            "local_only": True,
            "execute_sync": True,
            "approve_revision": True,
        },
    )
    assert rev_resp.status_code == 201
    rev_run = rev_resp.json()
    assert rev_run["state"] == "COMPLETED"
    assert rev_run["result_status"] == "PROVED_SCOPED"
    assert rev_run["parent_run_id"] == run_data["id"]

    # 8. Export JSON, Markdown, CSV + authorized signed download
    for fmt in ("json", "markdown", "csv"):
        exp = client.post(f"/v1/runs/{rev_run['id']}/exports", headers=hdrs, json={"format": fmt})
        assert exp.status_code == 201, exp.text
        dl_url = exp.json()["download_url"]
        dl = client.get(dl_url, headers=hdrs)
        assert dl.status_code == 200
        assert dl.headers["x-content-type-options"] == "nosniff"


def test_sql_ghcn_lifecycle_and_snapshot_invalidation(client: TestClient) -> None:
    owner = f"owner_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"sql-{uuid4().hex[:6]}", "Climate Verify")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    # 1. Register NOAA GHCN-Daily source
    src = client.post(
        "/v1/sources",
        headers=hdrs,
        json={
            "slug": f"ghcn-{uuid4().hex[:5]}",
            "name": "NOAA GHCN-Daily Sample",
            "connector_id": "noaa_ghcn_daily",
            "owner": "climate-team",
            "license": "public-domain",
            "access_scope": "public",
            "origin_kind": "test_synthetic",
        },
    )
    assert src.status_code == 201, src.text
    src_id = src.json()["id"]

    # 2. Ingest CSV with missing value and quality-flagged anomaly
    csv_body = (
        "station_id,obs_date,element,value,qflag\n"
        "USW00001,2024-07-15,TMAX,325,\n"
        "USW00002,2024-07-15,TMAX,290,\n"
        "USW00003,2024-07-15,TMAX,,\n"
        "USW00004,2024-07-15,TMAX,490,X\n"
    )
    ing = client.post(
        f"/v1/sources/{src_id}/ingestions",
        headers=hdrs,
        json={"format_kind": "csv", "inline_content": csv_body, "origin_kind": "test_synthetic"},
    )
    assert ing.status_code == 201, ing.text
    snap = ing.json()
    assert snap["approval_state"] == "needs_review"  # qflag X triggered anomaly flag
    assert snap["quality_report"]["missing_counts"] == {"station_id": 0, "obs_date": 0, "element": 0}
    snap_id = snap["id"]

    # 3. Approve snapshot
    ap = client.post(f"/v1/snapshots/{snap_id}/approve", headers=hdrs, json={"decision": "approved"})
    assert ap.status_code == 200
    assert ap.json()["approval_state"] == "approved"

    # 4. Create approved SQL contract & run
    c_resp = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "GHCN TMAX > 30C fraction",
            "adapter": "sql",
            "classification": "public",
            "spec": {
                "adapter": "sql",
                "snapshot_id": snap_id,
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
                    "WHERE element = 'TMAX' AND obs_date = '2024-07-15' "
                    "AND value IS NOT NULL AND COALESCE(qflag, '') = ''"
                ),
                "oracle_kind": "ghcn_fraction_exceeding",
                "result_column": "frac",
                "units": "tenths_celsius",
                "target_date": "2024-07-15",
                "threshold_celsius": 30.0,
                "accepted_qflags": [""],
            },
        },
    )
    assert c_resp.status_code == 201, c_resp.text
    contract_id = c_resp.json()["id"]
    assert client.post(f"/v1/contracts/{contract_id}/approve", headers=hdrs, json={"decision": "approved"}).status_code == 200

    run_resp = client.post(
        "/v1/runs",
        headers={**hdrs, "Idempotency-Key": f"idem-{uuid4().hex[:8]}"},
        json={"contract_id": contract_id, "local_only": True, "execute_sync": True},
    )
    assert run_resp.status_code == 202, run_resp.text
    run_data = run_resp.json()
    assert run_data["state"] == "COMPLETED"
    assert run_data["result_status"] == "TESTED_SNAPSHOT"
    claim_id = run_data["claims"][0]["id"]

    # 5. Reject snapshot later -> downstream claim & evidence marked is_stale = True!
    rej = client.post(f"/v1/snapshots/{snap_id}/approve", headers=hdrs, json={"decision": "rejected"})
    assert rej.status_code == 200
    assert rej.json()["invalidated"] is True
    assert rej.json()["downstream_invalidated"]["claims_invalidated"] >= 1

    ev = client.get(f"/v1/claims/{claim_id}/evidence", headers=hdrs).json()
    assert ev["claim"]["is_stale"] is True


def test_rbac_viewer_cannot_mutate_and_privacy_preview_works(client: TestClient) -> None:
    owner = f"owner_{uuid4().hex[:6]}"
    viewer = f"viewer_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"rbac-{uuid4().hex[:6]}", "RBAC Test")
    owner_hdrs = auth_headers(owner, workspace_id=ws["id"])
    viewer_hdrs = auth_headers(viewer, workspace_id=ws["id"])

    add = client.post(
        f"/v1/workspaces/{ws['id']}/memberships",
        headers=owner_hdrs,
        json={"user_id": viewer, "role": "viewer"},
    )
    assert add.status_code == 201

    # Viewer cannot create contracts or update privacy policy
    deny = client.post(
        "/v1/contracts",
        headers=viewer_hdrs,
        json={"title": "x", "adapter": "algebra", "spec": {}},
    )
    assert deny.status_code == 403

    # Owner updates privacy policy and previews egress
    pol = client.put(
        "/v1/privacy/policy",
        headers=owner_hdrs,
        json={
            "allow_external_inference": True,
            "allowed_classifications": ["public"],
            "allow_exact_math_coefficients": True,
            "allow_abstract_sql_schema": False,
        },
    )
    assert pol.status_code == 200
    assert pol.json()["version"] == 2

    prev = client.post(
        "/v1/privacy/preview",
        headers=owner_hdrs,
        json={
            "adapter": "algebra",
            "classification": "public",
            "local_only": False,
            "variable": "x",
            "parameters": ["a"],
            "predicate_expr": "a*x = 1",
        },
    )
    assert prev.status_code == 200
    assert prev.json()["egress_allowed"] is True
    assert prev.json()["projected_payload"] is not None

    # Audit log returns redacted records
    aud = client.get("/v1/audit-events", headers=owner_hdrs)
    assert aud.status_code == 200
    assert len(aud.json()["events"]) >= 2


def test_sources_list_provenance_format_mismatch_and_snapshot_history(client: TestClient) -> None:
    owner = f"src_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"src-{uuid4().hex[:6]}", "Sources Test")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    reg = client.post(
        "/v1/sources",
        headers=hdrs,
        json={
            "slug": "weather-prod",
            "name": "Weather Prod",
            "connector_id": "noaa_ghcn_daily",
            "owner": "climate-team",
            "license": "internal-only",
            "access_scope": "internal",
            "origin_kind": "production",
        },
    )
    assert reg.status_code == 201, reg.text
    src_id = reg.json()["id"]

    listed = client.get("/v1/sources", headers=hdrs).json()["sources"]
    assert listed[0]["owner"] == "climate-team"
    assert listed[0]["access_scope"] == "internal"

    # Format mismatch rejected
    bad_fmt = client.post(
        f"/v1/sources/{src_id}/ingestions",
        headers=hdrs,
        json={"format_kind": "json", "inline_content": "[]", "origin_kind": "production"},
    )
    assert bad_fmt.status_code == 422
    assert bad_fmt.json()["reason_code"] == "SOURCE_FORMAT_MISMATCH"

    # Ingest CSV with an identical duplicate key and verify snapshot history endpoint persists quality report
    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S1,2024-07-15,TMAX,320,\n"
    )
    ing = client.post(
        f"/v1/sources/{src_id}/ingestions",
        headers=hdrs,
        json={"format_kind": "csv", "inline_content": csv_data, "origin_kind": "production"},
    )
    assert ing.status_code == 201, ing.text
    assert ing.json()["quality_report"]["duplicate_key_count"] == 1
    assert ing.json()["quality_report"]["passed_strict_checks"] is False

    history = client.get(f"/v1/sources/{src_id}/snapshots", headers=hdrs)
    assert history.status_code == 200, history.text
    snaps = history.json()["snapshots"]
    assert len(snaps) == 1
    assert snaps[0]["id"] == ing.json()["id"]
    assert snaps[0]["quality_report"]["duplicate_key_count"] == 1
