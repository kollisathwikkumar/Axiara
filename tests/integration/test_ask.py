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
    assert "denominator" in data["headline"].lower()
    assert data["counterexample_text"] is not None
    assert data["corrected_cases"]
    assert any("no solution" in case for case in data["corrected_cases"])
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


def test_ask_parameterized_cubic_returns_checked_repair(client: TestClient) -> None:
    user = f"cubic_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"cubic-{uuid4().hex[:5]}", "Cubic")
    response = client.post(
        "/v1/ask", headers=auth_headers(user, workspace_id=ws["id"]),
        json={"prompt": "Check x^3 = a^3 with answer x = 0", "private_mode": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "DISPROVED"
    assert any("real_cbrt" in case for case in body["corrected_cases"])


def test_ask_cube_root_repair_end_to_end(client: TestClient) -> None:
    user = f"root_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"root-{uuid4().hex[:5]}", "Cube root")
    response = client.post(
        "/v1/ask", headers=auth_headers(user, workspace_id=ws["id"]),
        json={"prompt": "Check x^3 = a with answer x = 0", "private_mode": True},
    )
    assert response.status_code == 200, response.text
    body = response.json()
    assert body["status"] == "DISPROVED"
    assert any("real_cbrt(a)" in case for case in body["corrected_cases"])


def test_ask_csv_average_matches_question_not_fraction(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Avg")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,200,\n"
        "S2,2024-07-15,TMAX,300,\n"
        "S3,2024-07-15,TMAX,,\n"
        "S4,2024-07-15,TMAX,500,X\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What was the average temperature on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "TESTED_SNAPSHOT"
    assert data["data_contract"]["metric"] == "avg"
    assert data["data_contract"]["threshold"] is None
    assert data["evidence"]["oracle_result"]["result_value"] == 25.0
    assert "25.00°C" in data["headline"]


def test_ask_csv_count_below_20c_matches_question(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Count")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,150,\n"
        "S2,2024-07-15,TMAX,200,\n"
        "S3,2024-07-15,TMAX,195,\n"
        "S4,2024-07-15,TMAX,100,\n"
        "S4,2024-07-15,TMAX,350,\n"  # conflicting duplicate excluded
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "How many stations were below 20°C on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "TESTED_SNAPSHOT"
    assert data["data_contract"]["metric"] == "count"
    assert data["data_contract"]["comparison"] == "<"
    assert data["data_contract"]["threshold_celsius"] == 20.0
    assert data["evidence"]["oracle_result"]["result_value"] == 2
    assert data["evidence"]["oracle_result"]["excluded_duplicate"] == 2
    assert "2 valid TMAX station(s)" in data["headline"]


def test_ask_csv_missing_date_or_threshold_asks_clarification(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Clarify CSV")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,325,\n"
    r_no_date = client.post(
        "/v1/ask",
        headers=hdrs,
        json={"prompt": "What fraction of stations exceeded 30°C?", "attachment_content": csv_data, "private_mode": True},
    )
    assert r_no_date.status_code == 200
    assert r_no_date.json()["outcome"] == "needs_clarification"
    assert "date" in r_no_date.json()["data_contract"]["missing_fields"]

    r_no_thresh = client.post(
        "/v1/ask",
        headers=hdrs,
        json={"prompt": "What fraction of stations exceeded the limit on 2024-07-15?", "attachment_content": csv_data, "private_mode": True},
    )
    assert r_no_thresh.status_code == 200
    assert r_no_thresh.json()["outcome"] == "needs_clarification"
    assert "threshold" in r_no_thresh.json()["data_contract"]["missing_fields"]

    r_no_unit = client.post(
        "/v1/ask",
        headers=hdrs,
        json={"prompt": "What fraction of stations exceeded 30 on 2024-07-15?", "attachment_content": csv_data, "private_mode": True},
    )
    assert r_no_unit.status_code == 200
    assert r_no_unit.json()["outcome"] == "needs_clarification"
    assert any("unit" in a.lower() for a in r_no_unit.json()["data_contract"]["ambiguities"])


def test_ask_csv_fahrenheit_conversion_recorded_in_contract(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Fahr")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S2,2024-07-15,TMAX,280,\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What fraction of stations exceeded 86°F on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["status"] == "TESTED_SNAPSHOT"
    assert data["data_contract"]["threshold"] == 86.0
    assert data["data_contract"]["threshold_unit"] == "fahrenheit"
    assert data["data_contract"]["threshold_celsius"] == 30.0
    assert "50.0%" in data["headline"]
    assert "86°F" in data["headline"]


def test_ask_csv_tmin_element_respected(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask TMIN")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,350,\n"
        "S1,2024-07-15,TMIN,100,\n"
        "S2,2024-07-15,TMAX,380,\n"
        "S2,2024-07-15,TMIN,140,\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What was the average TMIN on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "verified"
    assert data["data_contract"]["element"] == "TMIN"
    assert data["evidence"]["oracle_result"]["result_value"] == 12.0
    assert "12.00°C" in data["headline"]


def test_ask_csv_multiple_requested_elements_requests_clarification(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Multi Elem")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,350,\n"
        "S1,2024-07-15,TMIN,100,\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What was the average TMAX and TMIN on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["outcome"] == "needs_clarification"
    assert data["data_contract"]["element"] is None
    assert any("multiple elements" in a.lower() for a in data["data_contract"]["ambiguities"])


def test_ask_csv_invalid_date_requests_clarification(client: TestClient, monkeypatch) -> None:
    from axiara.api.routes import ask as ask_route
    from axiara.reason.interpreter import DataQuestionContract, InterpretedTask

    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Bad Date")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,325,\n"
    for bad_date in ("2024-99-99", "2023-02-29"):
        resp = client.post(
            "/v1/ask",
            headers=hdrs,
            json={
                "prompt": f"What fraction of stations exceeded 30°C on {bad_date}?",
                "attachment_content": csv_data,
                "private_mode": True,
            },
        )
        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["outcome"] == "needs_clarification"
        assert data.get("status") != "TESTED_SNAPSHOT"

    # Also verify ask.py's defense-in-depth guard directly when given a complete contract with 2024-99-99
    bad_contract = DataQuestionContract(
        metric="fraction",
        comparison=">",
        threshold=30.0,
        threshold_unit="celsius",
        threshold_celsius=30.0,
        element="TMAX",
        target_date="2024-99-99",
    )
    monkeypatch.setattr(
        ask_route,
        "interpret_user_prompt",
        lambda *_a, **_kw: InterpretedTask(
            kind="sql_csv",
            title="Bypassed",
            csv_content=csv_data,
            target_date="2024-99-99",
            threshold_celsius=30.0,
            data_contract=bad_contract,
        ),
    )
    direct = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What fraction of stations exceeded 30°C on 2024-99-99?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert direct.status_code == 200, direct.text
    direct_data = direct.json()
    assert direct_data["outcome"] == "needs_clarification"
    assert direct_data["headline"] == "Clarify target date"
    assert "valid calendar date" in direct_data["summary"].lower()


def test_ask_csv_negated_comparison_range_and_pasted_multi_element(client: TestClient) -> None:
    user = f"ask_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user, f"ask-{uuid4().hex[:5]}", "Ask Remaining Fixes")
    hdrs = auth_headers(user, workspace_id=ws["id"])

    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,200,\n"
        "S2,2024-07-15,TMAX,300,\n"
        "S3,2024-07-15,TMAX,350,\n"
    )
    # not above 30°C -> <= 30°C (S1=20°C and S2=30°C -> 2/3, not 1/3)
    neg = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What fraction of stations were not above 30°C on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert neg.status_code == 200, neg.text
    neg_data = neg.json()
    assert neg_data["outcome"] == "verified"
    assert neg_data["status"] == "TESTED_SNAPSHOT"
    assert neg_data["data_contract"]["comparison"] == "<="
    assert neg_data["evidence"]["oracle_result"]["numerator"] == 2
    assert neg_data["evidence"]["oracle_result"]["denominator"] == 3

    # between 20°C and 30°C -> needs_clarification (never unfiltered count of 3)
    rng = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "How many stations were between 20°C and 30°C on 2024-07-15?",
            "attachment_content": csv_data,
            "private_mode": True,
        },
    )
    assert rng.status_code == 200, rng.text
    rng_data = rng.json()
    assert rng_data["outcome"] == "needs_clarification"
    assert rng_data.get("status") != "TESTED_SNAPSHOT"

    # Pasted CSV with TMAX and TMIN when question selects TMIN -> verified TMIN average
    pasted = (
        "What was the average TMIN on 2024-07-15?\n\n"
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-14,TMAX,350,\n"
        "S1,2024-07-15,TMAX,380,\n"
        "S1,2024-07-15,TMIN,100,\n"
        "S2,2024-07-15,TMIN,140,\n"
    )
    pst = client.post("/v1/ask", headers=hdrs, json={"prompt": pasted, "private_mode": True})
    assert pst.status_code == 200, pst.text
    pst_data = pst.json()
    assert pst_data["outcome"] == "verified"
    assert pst_data["status"] == "TESTED_SNAPSHOT"
    assert pst_data["data_contract"]["element"] == "TMIN"
    assert pst_data["data_contract"]["target_date"] == "2024-07-15"
    assert pst_data["evidence"]["oracle_result"]["result_value"] == 12.0
