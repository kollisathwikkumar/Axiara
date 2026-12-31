"""Regression and security tests covering production readiness audit fixes."""

from __future__ import annotations

import json
import logging
import os
import time
from io import BytesIO
from unittest.mock import patch
from uuid import UUID, uuid4

import httpx
import pytest
from botocore.response import StreamingBody
from fastapi.testclient import TestClient
from pydantic import ValidationError as SettingsError

from axiara.api.app import create_app
from axiara.auth.oidc import mint_dev_token
from axiara.config import Settings, get_settings, reset_settings_cache
from axiara.core.errors import AuthorizationError, AxiaraError, ValidationError
from axiara.reason.deepseek import ChatReplyResult
from axiara.reason.gateway import ProviderEgressGateway
from axiara.reason.gateway_config import GatewaySettings
from axiara.reason.gateway_service import create_gateway_app
from axiara.storage.b2_store import B2ObjectStore
from axiara.storage.signed_urls import create_signed_download_token, verify_signed_download_token
from axiara.verify.algebra.worker import _run_algebra_remote
from axiara.verify.runner_service import create_runner_app
from axiara.verify.sql.sandbox import execute_sql_sandboxed
from tests.conftest import auth_headers, create_workspace_for


def _make_prod_settings_kwargs(**overrides):
    base = {
        "_env_file": None,
        "env": "production",
        "database_url": "postgresql+psycopg://axiara_app:strongpw@db.example.com:5432/axiara",
        "signing_secret": "s" * 40,
        "gateway_shared_secret": "g" * 40,
        "bridge_assertion_keys": json.dumps({"b1": "b" * 40}),
        "bridge_active_kid": "b1",
        "bridge_issuer": "https://worker.example.com",
        "bridge_audience": "axiara-python-api",
        "gateway_quota_backend": "postgres",
        "sandbox_backend": "remote_runner",
        "checker_runner_url": "http://checker:8090",
        "checker_runner_secret": "c" * 40,
        "provider_gateway_url": "http://egress-gateway:8091",
        "cors_origins": "https://axiara-workspace.pages.dev",
        "enable_dev_auth": False,
        "auth_mode": "bridge",
    }
    base.update(overrides)
    return base


def test_production_config_rejects_loopback_database_urls() -> None:
    for url in (
        "postgresql+psycopg://app:pw@127.0.0.1:5432/axiara",
        "postgresql+psycopg://app:pw@[::1]:5432/axiara",
        "postgresql+psycopg://app:pw@localhost:5432/axiara",
    ):
        with pytest.raises(SettingsError, match="loopback"):
            Settings(**_make_prod_settings_kwargs(database_url=url))
        with pytest.raises(SettingsError, match="loopback"):
            GatewaySettings(
                _env_file=None,
                env="production",
                database_url=url,
                gateway_shared_secret="g" * 40,
                gateway_quota_backend="postgres",
            )


def test_api_body_size_cap_security_headers_and_structured_logs(caplog) -> None:
    old = os.environ.get("AXIARA_MAX_REQUEST_BYTES")
    os.environ["AXIARA_MAX_REQUEST_BYTES"] = "65536"
    reset_settings_cache()
    try:
        app = create_app()
        c = TestClient(app)
        with caplog.at_level(logging.INFO, logger="axiara.api"):
            oversized = c.post(
                "/v1/workspaces",
                content=b"x" * 70_000,
                headers={"Content-Type": "application/json", "Authorization": "Bearer secret-token-should-not-log"},
            )
        assert oversized.status_code == 413
        assert oversized.json()["reason_code"] == "PAYLOAD_TOO_LARGE"
        assert oversized.headers["x-content-type-options"] == "nosniff"
        assert oversized.headers["x-frame-options"] == "DENY"
        assert oversized.headers["cross-origin-opener-policy"] == "same-origin"
        assert oversized.headers["cross-origin-resource-policy"] == "same-origin"
        assert "x-correlation-id" in oversized.headers

        # Structured JSON log must NOT contain auth token or query parameters
        log_lines = [rec.message for rec in caplog.records if "http.request" in rec.message]
        assert log_lines
        parsed = json.loads(log_lines[-1])
        assert parsed["status_code"] == 413
        assert "duration_ms" in parsed
        assert "secret-token-should-not-log" not in log_lines[-1]
    finally:
        if old is None:
            os.environ.pop("AXIARA_MAX_REQUEST_BYTES", None)
        else:
            os.environ["AXIARA_MAX_REQUEST_BYTES"] = old
        reset_settings_cache()


def test_api_rate_limit_enforced_with_retry_after() -> None:
    old = os.environ.get("AXIARA_API_RATE_LIMIT_PER_MINUTE")
    os.environ["AXIARA_API_RATE_LIMIT_PER_MINUTE"] = "10"
    reset_settings_cache()
    try:
        c = TestClient(create_app())
        statuses = [c.get("/v1/meta").status_code for _ in range(12)]
        assert 429 in statuses
        limited = c.get("/v1/meta")
        assert limited.status_code == 429
        assert limited.json()["reason_code"] == "RATE_LIMITED"
        assert int(limited.headers["retry-after"]) >= 1
    finally:
        if old is None:
            os.environ.pop("AXIARA_API_RATE_LIMIT_PER_MINUTE", None)
        else:
            os.environ["AXIARA_API_RATE_LIMIT_PER_MINUTE"] = old
        reset_settings_cache()


def test_signed_download_token_keyring_rotation() -> None:
    tid, aid = uuid4(), uuid4()
    sha = "a" * 64
    ring = {"v1": "1" * 40, "v2": "2" * 40}
    tok_v2, _ = create_signed_download_token(
        secret=ring["v2"], tenant_id=tid, artifact_id=aid, content_hash=sha, key_id="v2"
    )
    assert (
        verify_signed_download_token(
            secret=ring["v1"],
            token=tok_v2,
            expected_tenant_id=tid,
            expected_artifact_id=aid,
            keyring=ring,
        )
        == sha
    )
    # Unknown kid must fail closed
    with pytest.raises(AuthorizationError):
        verify_signed_download_token(
            secret=ring["v1"],
            token=tok_v2,
            expected_tenant_id=tid,
            expected_artifact_id=aid,
            keyring={"v1": ring["v1"]},
        )


def test_ask_chat_uses_tenant_scoped_rate_key(client: TestClient) -> None:
    owner = f"chatrk_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"chatrk-{uuid4().hex[:6]}", "Chat Rate Key")
    hdrs = auth_headers(owner, workspace_id=ws["id"])
    put_pol = client.put(
        "/v1/privacy/policy",
        headers=hdrs,
        json={
            "allow_external_inference": True,
            "allow_public_chat": True,
            "allowed_classifications": ["public"],
            "allow_exact_math_coefficients": False,
            "allow_abstract_sql_schema": False,
            "retention_days": 30,
        },
    )
    assert put_pol.status_code == 200

    captured: dict[str, str | None] = {}

    async def _fake_forward_chat(self, *, raw_envelope, shared_secret, clearance_token, rate_key=None):
        captured["rate_key"] = rate_key
        return ChatReplyResult(content="Hello from stub.", model="deepseek-chat", tokens_used=5)

    old_key = os.environ.get("AXIARA_DEEPSEEK_API_KEY")
    os.environ["AXIARA_DEEPSEEK_API_KEY"] = "test-deepseek-stub-key"
    reset_settings_cache()
    try:
        with patch.object(ProviderEgressGateway, "forward_chat", new=_fake_forward_chat):
            resp = client.post(
                "/v1/ask",
                headers=hdrs,
                json={"prompt": "Hello Axiara", "privacy_mode": "external_chat", "classification": "public"},
            )
        assert resp.status_code == 200, resp.text
        assert captured["rate_key"] == f"tenant:{ws['id']}"
    finally:
        if old_key is None:
            os.environ.pop("AXIARA_DEEPSEEK_API_KEY", None)
        else:
            os.environ["AXIARA_DEEPSEEK_API_KEY"] = old_key
        reset_settings_cache()


def test_ask_ghcn_ast_sql_builder_executes_cleanly(client: TestClient) -> None:
    owner = f"astsql_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"astsql-{uuid4().hex[:6]}", "AST SQL")
    csv_data = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S2,2024-07-15,TMAX,280,\n"
        "S3,2024-07-15,TMAX,,\n"
        "S4,2024-07-15,TMAX,400,X\n"
    )
    resp = client.post(
        "/v1/ask",
        headers=auth_headers(owner, workspace_id=ws["id"]),
        json={
            "prompt": "What fraction of TMAX stations exceeded 30 C on 2024-07-15?",
            "attachment_content": csv_data,
            "attachment_name": "ghcn.csv",
            "private_mode": True,
        },
    )
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert body["outcome"] == "verified"
    assert body["status"] == "TESTED_SNAPSHOT"
    assert body["evidence"]["oracle_result"]["result_value"] == pytest.approx(0.5)


def test_pagination_enum_filters_and_contract_versions(client: TestClient) -> None:
    owner = f"pag_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"pag-{uuid4().hex[:6]}", "Pagination WS")
    hdrs = auth_headers(owner, workspace_id=ws["id"])

    # Invalid enum filters fail closed with 422
    assert client.get("/v1/runs?state=BOGUS", headers=hdrs).status_code == 422
    assert client.get("/v1/runs?result_status=BOGUS", headers=hdrs).status_code == 422

    # Create 3 contracts (root -> v2 -> v3) + unrelated root
    c1 = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "v1",
            "adapter": "algebra",
            "spec": {"adapter": "algebra", "variable": "x", "predicate": "x = 1", "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "1"}]},
        },
    ).json()
    c2 = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "v2",
            "adapter": "algebra",
            "parent_id": c1["id"],
            "spec": {"adapter": "algebra", "variable": "x", "predicate": "x = 2", "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "2"}]},
        },
    ).json()
    c3 = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "v3",
            "adapter": "algebra",
            "parent_id": c2["id"],
            "spec": {"adapter": "algebra", "variable": "x", "predicate": "x = 3", "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "3"}]},
        },
    ).json()
    _other = client.post(
        "/v1/contracts",
        headers=hdrs,
        json={
            "title": "unrelated",
            "adapter": "algebra",
            "spec": {"adapter": "algebra", "variable": "x", "predicate": "x = 9", "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "9"}]},
        },
    ).json()

    versions = client.get(f"/v1/contracts/{c3['id']}/versions", headers=hdrs).json()["versions"]
    assert [v["id"] for v in versions] == [c1["id"], c2["id"], c3["id"]]

    page1 = client.get("/v1/contracts?limit=2&offset=0", headers=hdrs).json()["contracts"]
    page2 = client.get("/v1/contracts?limit=2&offset=2", headers=hdrs).json()["contracts"]
    assert len(page1) == 2
    assert len(page2) == 2
    assert {c["id"] for c in page1}.isdisjoint({c["id"] for c in page2})

    assert len(client.get("/v1/workspaces/{}/memberships?limit=1&offset=0".format(ws["id"]), headers=hdrs).json()["memberships"]) == 1
    assert len(client.get("/v1/audit-events?limit=1&offset=0", headers=hdrs).json()["events"]) == 1


def test_workspace_deletion_requires_owner_reauth_and_slug_confirm(client: TestClient) -> None:
    owner = f"delown_{uuid4().hex[:6]}"
    admin = f"deladm_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"del-{uuid4().hex[:6]}", "Delete Me")
    ws_id = ws["id"]
    slug = ws["slug"]
    owner_hdrs = auth_headers(owner, workspace_id=ws_id)

    client.post(f"/v1/workspaces/{ws_id}/memberships", headers=owner_hdrs, json={"user_id": admin, "role": "admin"})
    assert client.delete(f"/v1/workspaces/{ws_id}?confirm_slug={slug}", headers=auth_headers(admin, workspace_id=ws_id)).status_code == 403

    # Stale auth_time must be rejected
    stale_tok = mint_dev_token(settings=get_settings(), user_id=owner, auth_time=int(time.time()) - 3600)
    stale_hdrs = {"Authorization": f"Bearer {stale_tok}", "X-Workspace-Id": ws_id}
    r_stale = client.delete(f"/v1/workspaces/{ws_id}?confirm_slug={slug}", headers=stale_hdrs)
    assert r_stale.status_code == 401
    assert r_stale.json()["reason_code"] == "REAUTH_REQUIRED"

    # Wrong slug confirmation must be rejected
    r_slug = client.delete(f"/v1/workspaces/{ws_id}?confirm_slug=wrong-slug", headers=owner_hdrs)
    assert r_slug.status_code == 422
    assert r_slug.json()["reason_code"] == "CONFIRM_SLUG_MISMATCH"

    # Create a run + CSV artifact inside workspace to verify cascade order works cleanly with ON DELETE RESTRICT
    csv_res = client.post(
        "/v1/ask",
        headers=owner_hdrs,
        json={
            "prompt": "What fraction of TMAX stations exceeded 30 C on 2024-07-15?",
            "attachment_content": "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,320,\n",
            "private_mode": True,
        },
    )
    assert csv_res.status_code == 200

    # Valid fresh-reauth owner delete succeeds and workspace disappears
    r_del = client.delete(f"/v1/workspaces/{ws_id}?confirm_slug={slug}", headers=owner_hdrs)
    assert r_del.status_code == 200, r_del.text
    assert r_del.json()["deleted"] is True
    assert client.get("/v1/runs", headers=owner_hdrs).status_code == 403


def test_gateway_and_runner_services_security_headers_and_validation() -> None:
    gs = GatewaySettings(_env_file=None, env="test", gateway_shared_secret="g" * 40, gateway_quota_backend="memory")
    gw_client = TestClient(create_gateway_app(settings_override=gs))
    h = gw_client.get("/healthz")
    assert h.status_code == 200
    assert h.headers["x-content-type-options"] == "nosniff"
    assert h.headers["x-frame-options"] == "DENY"
    assert h.headers["cache-control"] == "no-store"

    # Extra unknown field rejected by strict Pydantic schema
    bad = gw_client.post(
        "/v1/forward-chat",
        json={"envelope": {}, "clearance_token": "abc", "unexpected": 1},
        headers={"X-Axiara-Gateway-Secret": "g" * 40},
    )
    assert bad.status_code == 422
    assert bad.json()["reason_code"] == "GATEWAY_REQUEST_INVALID"

    runner_client = TestClient(create_runner_app())
    rh = runner_client.get("/healthz")
    assert rh.status_code == 200
    assert rh.headers["x-content-type-options"] == "nosniff"
    assert rh.headers["x-frame-options"] == "DENY"


def test_remote_clients_handle_non_json_proxy_errors() -> None:
    def _html_502(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(502, text="<html>Bad Gateway</html>", headers={"Content-Type": "text/html"})

    def _html_200(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>Unexpected Proxy Page</html>", headers={"Content-Type": "text/html"})

    mock_client_502 = httpx.Client(transport=httpx.MockTransport(_html_502))
    mock_client_200 = httpx.Client(transport=httpx.MockTransport(_html_200))

    # Algebra remote handles non-JSON 200 without raising JSONDecodeError
    with patch("axiara.verify.algebra.worker.httpx.Client", return_value=mock_client_200):
        rep = _run_algebra_remote(
            runner_url="http://runner.internal:8090",
            runner_secret="r" * 40,
            payload={"variable": "x", "parameters": [], "predicate": "x = 1", "domain_constraints": [], "candidate_branches": []},
            timeout_seconds=5,
        )
        assert rep.status == "UNKNOWN"
        assert rep.reason_code == "CHECKER_RUNNER_INVALID_RESPONSE"

    # SQL sandbox handles non-JSON 200 cleanly
    with patch("axiara.verify.sql.sandbox.httpx.Client", return_value=httpx.Client(transport=httpx.MockTransport(_html_200))):
        sb = execute_sql_sandboxed(
            sql="SELECT 1",
            table_name="t",
            columns=[{"name": "a", "duckdb_type": "INTEGER"}],
            rows=[],
            runner_url="http://runner.internal:8090",
            runner_secret="r" * 40,
        )
        assert not sb.ok
        assert sb.error_code == "CHECKER_RUNNER_INVALID_RESPONSE"

    # Gateway client handles non-JSON 502 cleanly
    gs = Settings(
        _env_file=None,
        env="test",
        provider_gateway_url="http://egress.internal:8091",
        gateway_shared_secret="g" * 40,
    )
    gw = ProviderEgressGateway(gs, use_remote=True)
    with patch("axiara.reason.gateway.httpx.AsyncClient", return_value=httpx.AsyncClient(transport=httpx.MockTransport(_html_502))):
        import asyncio

        with pytest.raises(AxiaraError) as exc_info:
            asyncio.run(gw.forward_chat(raw_envelope={}, shared_secret="g" * 40, clearance_token="tok"))
        assert exc_info.value.status_code == 502
    mock_client_502.close()


def test_b2_store_enforces_max_read_bytes() -> None:
    class BigBodyS3:
        def get_object(self, **_kwargs):
            return {"ContentLength": 200, "Body": StreamingBody(BytesIO(b"a" * 200), 200)}

    store = B2ObjectStore(BigBodyS3(), "test-bucket", max_read_bytes=64)
    with pytest.raises(ValidationError, match="maximum allowed size"):
        store.get_bytes("tenants/t1/snapshots/aa/test.bin")


def test_sql_export_inherits_snapshot_origin(client: TestClient) -> None:
    owner = f"exporg_{uuid4().hex[:6]}"
    ws = create_workspace_for(client, owner, f"exporg-{uuid4().hex[:6]}", "Export Origin")
    hdrs = auth_headers(owner, workspace_id=ws["id"])
    ask = client.post(
        "/v1/ask",
        headers=hdrs,
        json={
            "prompt": "What fraction of TMAX stations exceeded 30 C on 2024-07-15?",
            "attachment_content": "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,320,\n",
            "private_mode": True,
        },
    )
    assert ask.status_code == 200
    run_id = ask.json()["run_id"]
    exp = client.post(f"/v1/runs/{run_id}/exports", headers=hdrs, json={"format": "json"})
    assert exp.status_code == 201
    # Verify via DB that the artifact inherited test_synthetic instead of hardcoded production
    from sqlalchemy import select

    from axiara.db.models import Artifact
    from axiara.db.rls import set_tenant_context
    from axiara.db.session import session_scope

    with session_scope() as db:
        set_tenant_context(db, UUID(ws["id"]), owner)
        art = db.execute(select(Artifact).where(Artifact.id == UUID(exp.json()["artifact_id"]))).scalar_one()
        assert art.origin_kind == "test_synthetic"


def test_health_production_redacts_internal_details() -> None:
    os.environ["AXIARA_ENV"] = "production"
    os.environ["AXIARA_ENABLE_DEV_AUTH"] = "false"
    old_vals = {
        k: os.environ.get(k)
        for k in (
            "AXIARA_SIGNING_SECRET",
            "AXIARA_GATEWAY_SHARED_SECRET",
            "AXIARA_BRIDGE_ASSERTION_KEYS",
            "AXIARA_BRIDGE_ACTIVE_KID",
            "AXIARA_BRIDGE_ISSUER",
            "AXIARA_GATEWAY_QUOTA_BACKEND",
            "AXIARA_SANDBOX_BACKEND",
            "AXIARA_CHECKER_RUNNER_URL",
            "AXIARA_CHECKER_RUNNER_SECRET",
            "AXIARA_PROVIDER_GATEWAY_URL",
            "AXIARA_CORS_ORIGINS",
            "AXIARA_DATABASE_URL",
        )
    }
    os.environ["AXIARA_DATABASE_URL"] = "postgresql+psycopg://app:pw@db.example.com:5432/axiara"
    os.environ["AXIARA_SIGNING_SECRET"] = "s" * 40
    os.environ["AXIARA_GATEWAY_SHARED_SECRET"] = "g" * 40
    os.environ["AXIARA_BRIDGE_ASSERTION_KEYS"] = json.dumps({"b1": "b" * 40})
    os.environ["AXIARA_BRIDGE_ACTIVE_KID"] = "b1"
    os.environ["AXIARA_BRIDGE_ISSUER"] = "https://worker.example.com"
    os.environ["AXIARA_GATEWAY_QUOTA_BACKEND"] = "postgres"
    os.environ["AXIARA_SANDBOX_BACKEND"] = "remote_runner"
    os.environ["AXIARA_CHECKER_RUNNER_URL"] = "http://checker:8090"
    os.environ["AXIARA_CHECKER_RUNNER_SECRET"] = "c" * 40
    os.environ["AXIARA_PROVIDER_GATEWAY_URL"] = "http://egress-gateway:8091"
    os.environ["AXIARA_CORS_ORIGINS"] = "https://axiara-workspace.pages.dev"
    reset_settings_cache()
    try:
        from axiara.api.routes.health import root

        r = root(get_settings())
        assert "web_app" not in r
        assert "api_docs" not in r
        assert r["health"] == "/healthz"
    finally:
        os.environ["AXIARA_ENV"] = "test"
        os.environ["AXIARA_ENABLE_DEV_AUTH"] = "true"
        for k, v in old_vals.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v
        reset_settings_cache()
