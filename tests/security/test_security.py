"""Adversarial security test suite covering all trust boundaries in Axiara."""

from __future__ import annotations

import time
from uuid import uuid4

import jwt
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from axiara.config import Settings, get_settings
from axiara.core.errors import AuthorizationError, PolicyDeniedError, ValidationError
from axiara.ingestion.ssrf import validate_egress_url
from axiara.storage.object_store import LocalObjectStore
from axiara.storage.signed_urls import create_signed_download_token, verify_signed_download_token
from axiara.trace.reports import escape_csv_cell
from axiara.verify.algebra.parser import parse_formula
from axiara.verify.sql.parser import validate_readonly_sql
from axiara.verify.sql.sandbox import execute_sql_sandboxed
from tests.conftest import auth_headers, create_workspace_for


def test_postgres_role_has_no_superuser_or_bypassrls(rls_check) -> None:
    flags = rls_check()
    assert flags["rolsuper"] is False
    assert flags["rolbypassrls"] is False


def test_cross_tenant_rls_and_api_isolation(client: TestClient, app_engine) -> None:
    alice = f"alice_{uuid4().hex[:6]}"
    bob = f"bob_{uuid4().hex[:6]}"
    ws_a = create_workspace_for(client, alice, f"ten-a-{uuid4().hex[:5]}", "Tenant A")
    ws_b = create_workspace_for(client, bob, f"ten-b-{uuid4().hex[:5]}", "Tenant B")

    hdrs_a = auth_headers(alice, workspace_id=ws_a["id"])
    hdrs_b = auth_headers(bob, workspace_id=ws_b["id"])

    # Alice creates a contract in Tenant A
    c = client.post(
        "/v1/contracts",
        headers=hdrs_a,
        json={
            "title": "Alice secret contract",
            "adapter": "algebra",
            "spec": {
                "adapter": "algebra",
                "variable": "x",
                "parameters": [],
                "predicate": "x = 42",
                "domain_constraints": [],
                "candidate_branches": [{"guard": "true", "kind": "expression", "solution_expr": "42"}],
            },
        },
    ).json()

    # Bob CANNOT access Alice's contract via Tenant B header
    assert client.get(f"/v1/contracts/{c['id']}", headers=hdrs_b).status_code == 404
    # Bob CANNOT spoof Alice's X-Workspace-Id header
    assert client.get(f"/v1/contracts/{c['id']}", headers=auth_headers(bob, workspace_id=ws_a["id"])).status_code == 403

    # Raw SQL RLS check on non-superuser app role: Bob's tenant context sees 0 rows of Alice's contract
    with app_engine.begin() as conn:
        conn.execute(text("SELECT set_config('app.tenant_id', :tid, true)"), {"tid": ws_b["id"]})
        count = conn.execute(text("SELECT COUNT(*) FROM contracts WHERE id = :cid"), {"cid": c["id"]}).scalar_one()
        assert count == 0

    # Pooled connection leak check: new transaction without setting tenant_id sees 0 rows!
    with app_engine.begin() as conn:
        count = conn.execute(text("SELECT COUNT(*) FROM contracts")).scalar_one()
        assert count == 0


@pytest.mark.parametrize(
    "bad_expr",
    [
        "__import__('os').system('id') = 0",
        "eval('1+1') = 2",
        "sin(x) = 0",
        "x^9999 = 1",
        "x^y = 1",
        "(" * 50 + "x" + ")" * 50 + " = 0",
        "a = 1; DROP TABLE runs",
    ],
)
def test_malicious_algebra_expressions_rejected(bad_expr: str) -> None:
    with pytest.raises(ValidationError):
        parse_formula(bad_expr)


@pytest.mark.parametrize(
    "bad_sql",
    [
        "DROP TABLE observations",
        "DELETE FROM observations",
        "INSERT INTO observations VALUES ('a','b','c',1,'')",
        "SELECT * FROM observations; DROP TABLE observations",
        "SELECT value FROM read_csv_auto('/etc/passwd')",
        "SELECT getenv('AXIARA_DEEPSEEK_API_KEY') AS k FROM observations",
        "PRAGMA version",
        "COPY observations TO '/tmp/leak.csv'",
        "ATTACH '/tmp/x.db' AS x",
        "SELECT value FROM other_table",
        "SELECT secret_col FROM observations",
        "SELECT * FROM observations",
        "SELECT value FROM pg_catalog.pg_roles",
    ],
)
def test_malicious_sql_rejected_by_sqlglot(bad_sql: str) -> None:
    with pytest.raises(ValidationError):
        validate_readonly_sql(
            bad_sql,
            allowed_tables={"observations"},
            allowed_columns={"observations": {"station_id", "obs_date", "element", "value", "qflag"}},
        )


def test_duckdb_sandbox_blocks_external_access_even_directly() -> None:
    """Defense-in-depth: even bypassing SQLGlot, DuckDB itself blocks file/ext access."""
    res = execute_sql_sandboxed(
        sql="SELECT * FROM read_csv_auto('/etc/hosts')",
        table_name="observations",
        columns=[{"name": "value", "duckdb_type": "DOUBLE"}],
        rows=[{"value": 1.0}],
    )
    assert res.ok is False


@pytest.mark.parametrize(
    "bad_url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "http://127.0.0.1:5432/",
        "http://[::1]/",
        "https://[::ffff:127.0.0.1]/",
        "https://evil.example.com/data.csv",
        "https://user:pass@www.ncei.noaa.gov/data.csv",
        "file:///etc/passwd",
        "ftp://www.ncei.noaa.gov/data.csv",
    ],
)
def test_ssrf_urls_blocked(bad_url: str) -> None:
    with pytest.raises(PolicyDeniedError):
        validate_egress_url(
            bad_url,
            allowed_hosts=["www.ncei.noaa.gov", "127.0.0.1", "169.254.169.254", "::1", "::ffff:127.0.0.1"],
            require_https=True,
            resolve_dns=False,
        )


def test_object_store_blocks_path_traversal(tmp_path) -> None:
    store = LocalObjectStore(tmp_path / "store")
    with pytest.raises(ValidationError):
        store.get_bytes("../../etc/passwd")
    with pytest.raises(ValidationError):
        store.get_bytes("/etc/passwd")


def test_signed_download_token_blocks_tamper_and_wrong_tenant() -> None:
    secret = "test-secret-key-32-bytes-minimum!!"
    t1, t2, art = uuid4(), uuid4(), uuid4()
    tok, _ = create_signed_download_token(secret=secret, tenant_id=t1, artifact_id=art, content_hash="a" * 64, ttl_seconds=60)
    assert verify_signed_download_token(secret=secret, token=tok, expected_tenant_id=t1, expected_artifact_id=art) == "a" * 64

    with pytest.raises(AuthorizationError):
        verify_signed_download_token(secret=secret, token=tok, expected_tenant_id=t2, expected_artifact_id=art)

    with pytest.raises(AuthorizationError):
        verify_signed_download_token(secret=secret, token=tok + "x", expected_tenant_id=t1, expected_artifact_id=art)


def test_jwt_alg_none_and_expired_rejected(client: TestClient) -> None:
    settings = get_settings()
    bad_none = jwt.encode({"sub": "hacker", "iss": settings.oidc_issuer, "aud": settings.oidc_audience}, key="", algorithm="none")
    assert client.get("/v1/workspaces", headers={"Authorization": f"Bearer {bad_none}"}).status_code == 401

    expired = jwt.encode(
        {
            "sub": "user",
            "iss": settings.oidc_issuer,
            "aud": settings.oidc_audience,
            "iat": int(time.time()) - 7200,
            "exp": int(time.time()) - 3600,
        },
        settings.dev_jwt_secret,
        algorithm="HS256",
    )
    assert client.get("/v1/workspaces", headers={"Authorization": f"Bearer {expired}"}).status_code == 401


def test_production_config_fails_closed() -> None:
    with pytest.raises(ValueError):
        Settings(env="production", enable_dev_auth=True)
    with pytest.raises(ValueError):
        Settings(
            env="production",
            enable_dev_auth=False,
            signing_secret="a" * 40,
            gateway_shared_secret="b" * 40,
            oidc_jwks_url="https://idp.example/.well-known/jwks.json",
            cors_origins="*",
        )


def test_csv_formula_injection_escaped() -> None:
    assert escape_csv_cell("=CMD|'/C calc'!A0").startswith("'")
    assert escape_csv_cell("@SUM(1,1)").startswith("'")
    assert escape_csv_cell("+1+1").startswith("'")
    assert escape_csv_cell("-1+1").startswith("'")
