"""Integration tests for persistent per-user, per-workspace conversation history."""

from __future__ import annotations

from uuid import uuid4

from fastapi.testclient import TestClient

from tests.conftest import auth_headers, create_workspace_for


def test_conversations_lifecycle_isolation_and_reload(client: TestClient) -> None:
    user_a = f"conv_a_{uuid4().hex[:6]}"
    user_b = f"conv_b_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, user_a, f"conv-{uuid4().hex[:6]}", "Conversations Lab")
    hdrs_a = auth_headers(user_a, workspace_id=ws["id"])
    hdrs_b = auth_headers(user_b, workspace_id=ws["id"])

    add = client.post(
        f"/v1/workspaces/{ws['id']}/memberships",
        headers=hdrs_a,
        json={"user_id": user_b, "role": "analyst"},
    )
    assert add.status_code == 201

    # First ask creates a conversation automatically
    r1 = client.post(
        "/v1/ask",
        headers=hdrs_a,
        json={"prompt": "Check x² = 4 with answer x = 2", "private_mode": True},
    )
    assert r1.status_code == 200, r1.text
    d1 = r1.json()
    conv_id = d1["conversation_id"]
    assert conv_id
    assert d1["status"] == "DISPROVED"

    # Follow-up appends to the same conversation (verifies RLS context survives _execute_ask commit!)
    r2 = client.post(
        "/v1/ask",
        headers=hdrs_a,
        json={
            "conversation_id": conv_id,
            "prompt": "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
            "private_mode": True,
        },
    )
    assert r2.status_code == 200, r2.text
    d2 = r2.json()
    assert d2["conversation_id"] == conv_id
    assert d2["status"] == "PROVED_SCOPED"

    # Listing shows 1 conversation with 2 turns and latest status
    listed = client.get("/v1/conversations", headers=hdrs_a)
    assert listed.status_code == 200, listed.text
    convs = listed.json()["conversations"]
    assert len(convs) == 1
    assert convs[0]["id"] == conv_id
    assert convs[0]["message_count"] == 2
    assert convs[0]["last_status"] == "PROVED_SCOPED"

    # Reloading retrieves both full turns in order
    detail = client.get(f"/v1/conversations/{conv_id}", headers=hdrs_a)
    assert detail.status_code == 200, detail.text
    msgs = detail.json()["messages"]
    assert [m["seq"] for m in msgs] == [1, 2]
    assert msgs[0]["response"]["status"] == "DISPROVED"
    assert msgs[1]["response"]["status"] == "PROVED_SCOPED"

    # Another user in the same workspace cannot read, append, rename, or delete
    assert client.get(f"/v1/conversations/{conv_id}", headers=hdrs_b).status_code == 404
    assert client.post(
        "/v1/ask",
        headers=hdrs_b,
        json={"conversation_id": conv_id, "prompt": "Check x = 1 with answer x = 1", "private_mode": True},
    ).status_code == 404
    assert client.patch(f"/v1/conversations/{conv_id}", headers=hdrs_b, json={"title": "Hijack"}).status_code == 404
    assert client.delete(f"/v1/conversations/{conv_id}", headers=hdrs_b).status_code == 404

    # Rename
    ren = client.patch(f"/v1/conversations/{conv_id}", headers=hdrs_a, json={"title": "Algebra practice"})
    assert ren.status_code == 200
    assert ren.json()["title"] == "Algebra practice"

    # Delete cascades messages
    deleted = client.delete(f"/v1/conversations/{conv_id}", headers=hdrs_a)
    assert deleted.status_code == 200
    assert client.get(f"/v1/conversations/{conv_id}", headers=hdrs_a).status_code == 404
    assert client.get("/v1/conversations", headers=hdrs_a).json()["conversations"] == []
