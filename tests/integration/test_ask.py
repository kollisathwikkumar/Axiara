"""Integration tests for the intelligent plain-English `/v1/ask` endpoint."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from tests.conftest import auth_headers, create_workspace_for


def test_ask_unguarded_rational_eq_disproved_with_plain_explanation(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Lab")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "Verify (x² − a²)/(x − a) = b with answer x = b − a",
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "DISPROVED"
    assert "missing one parameter case" in data["headline"].lower()
    assert data["counterexample_text"] is not None
    assert len(data["corrected_cases"]) == 2
    assert data["privacy"]["decision"] == "LOCAL_ONLY"


def test_ask_repaired_guarded_rational_eq_proved(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Repaired")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "PROVED_SCOPED"
    assert "verified" in data["headline"].lower()


def test_ask_lost_root_quadratic(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Quad")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={"prompt": "Check x² = 4 with answer x = 2", "private_mode": True},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "DISPROVED"
    assert "missing a valid solution" in data["headline"].lower()


def test_ask_csv_ghcn_analysis(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask CSV")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "USW00001,2024-07-15,TMAX,325,\n"
        "USW00002,2024-07-15,TMAX,290,\n"
        "USW00003,2024-07-15,TMAX,,\n"
        "USW00004,2024-07-15,TMAX,490,X\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What fraction of stations exceeded 30°C on 2024-07-15?",
            "attachment_content": csv_data,
            "attachment_name": "ghcn.csv",
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "TESTED_SNAPSHOT"
    assert "50.0%" in data["headline"]


def test_ask_ambiguous_requests_clarification(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Clarify")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    resp = client.post("/v1/ask", headers=hdrs, json={"prompt": "help me check something"})
    assert resp.status_code == 200
    assert resp.json()["outcome"] == "needs_clarification"
    assert len(resp.json()["suggestions"]) >= 1
