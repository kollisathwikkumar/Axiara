"""Failing regression tests reproducing the independent review's 4 code/auth gaps:

1. P0 — Owner reauthentication MUST bind genuine user `auth_time`, separate from assertion `iat`.
2. P0 — Gateway MUST require a valid Shield clearance token on every request (reject missing tokens),
        and staging/production API/worker MUST route via dedicated remote gateway with zero direct fallback
        and zero provider API key held in API/worker Settings.
3. P1 — Egress gateway container MUST boot with dedicated minimal `GatewaySettings` (no unrelated API
        signing/OIDC/bridge/CORS settings) and forward actual provider calls with clearance + quota checks.
4. P1 — Real Better Auth session cookies (no `identityFn` mock) exercised end-to-end against live FastAPI.
"""

from __future__ import annotations

import json
import os
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from axiara.auth.service_assertion import (
    ReplayCache,
    mint_service_assertion,
    verify_service_assertion,
)
from axiara.config import Settings, reset_settings_cache
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import PolicyDeniedError
from axiara.reason.gateway import ProviderEgressGateway, issue_shield_clearance_token
from axiara.reason.schemas import AlgebraRepairProposal
from axiara.shield.projection import project_math_task

# ---------------------------------------------------------------------------
# Gap 1 (P0): Separate genuine user `auth_time` from assertion `iat`
# ---------------------------------------------------------------------------

def test_g1_bridge_assertion_does_not_conflate_iat_with_auth_time() -> None:
    secret = "s" * 40
    settings = Settings(
        _env_file=None,
        env="test",
        bridge_issuer="https://worker.axiara.test",
        bridge_audience="axiara-python-api",
        bridge_assertion_keys=json.dumps({"k1": secret}),
        bridge_active_kid="k1",
    )
    now = int(time.time())
    # Fresh assertion minted NOW, with NO auth_time claim -> Principal.auth_time MUST be None!
    tok_no_auth_time = mint_service_assertion(
        secret=secret,
        kid="k1",
        issuer="https://worker.axiara.test",
        audience="axiara-python-api",
        user_id="alice",
        jti=f"noat-{uuid4().hex}",
        ttl_seconds=60,
        now_ts=now,
    )
    p1 = verify_service_assertion(tok_no_auth_time, settings, replay_cache=ReplayCache(), now_ts=now)
    assert p1.issued_at is not None
    assert p1.auth_time is None, f"Assertion iat must NOT be treated as auth_time! Got {p1.auth_time}"

    # Fresh assertion minted NOW, with stale auth_time (10 min ago) -> auth_time stays stale!
    stale_auth = now - 600
    tok_stale = mint_service_assertion(
        secret=secret,
        kid="k1",
        issuer="https://worker.axiara.test",
        audience="axiara-python-api",
        user_id="alice",
        jti=f"stat-{uuid4().hex}",
        ttl_seconds=60,
        now_ts=now,
        auth_time=stale_auth,
    )
    p2 = verify_service_assertion(tok_stale, settings, replay_cache=ReplayCache(), now_ts=now)
    assert p2.auth_time is not None
    assert int(p2.auth_time.timestamp()) == stale_auth


def test_g1_transfer_owner_rejects_fresh_assertion_with_missing_or_stale_auth_time(test_db_urls: tuple[str, str]) -> None:
    secret = "k" * 48
    issuer = "https://worker.axiara.test"
    aud = "axiara-python-api"
    os.environ["AXIARA_AUTH_MODE"] = "bridge"
    os.environ["AXIARA_BRIDGE_ISSUER"] = issuer
    os.environ["AXIARA_BRIDGE_AUDIENCE"] = aud
    os.environ["AXIARA_BRIDGE_ASSERTION_KEYS"] = json.dumps({"b1": secret})
    os.environ["AXIARA_BRIDGE_ACTIVE_KID"] = "b1"
    reset_settings_cache()
    try:
        from axiara.api.app import create_app

        c = TestClient(create_app())
        owner = f"g1own_{uuid4().hex[:6]}"
        member = f"g1mem_{uuid4().hex[:6]}"
        slug = f"g1-{uuid4().hex[:6]}"

        def _req(method: str, path: str, user: str, *, ws_id: str = "", body: dict | None = None, auth_time: int | None = None):
            raw_body = json.dumps(body).encode("utf-8") if body is not None else b""
            import hashlib

            bh = hashlib.sha256(raw_body).hexdigest()
            tok = mint_service_assertion(
                secret=secret,
                kid="b1",
                issuer=issuer,
                audience=aud,
                user_id=user,
                jti=f"g1-{uuid4().hex}",
                ttl_seconds=60,
                method=method,
                path=path,
                workspace_id=ws_id,
                body_sha256=bh,
                auth_time=auth_time,
            )
            hdrs = {"X-Axiara-Assertion": tok}
            if ws_id:
                hdrs["X-Workspace-Id"] = ws_id
            if body is not None:
                hdrs["Content-Type"] = "application/json"
            return c.request(method, path, headers=hdrs, content=raw_body if body is not None else None)

        ws = _req("POST", "/v1/workspaces", owner, body={"slug": slug, "name": "Reauth Gap"}).json()
        ws_id = ws["id"]
        assert _req("POST", f"/v1/workspaces/{ws_id}/memberships", owner, ws_id=ws_id, body={"user_id": member, "role": "admin"}).status_code == 201

        # Fresh assertion (iat=now) WITHOUT auth_time MUST fail 401 REAUTH_REQUIRED!
        r_no_at = _req("POST", f"/v1/workspaces/{ws_id}/transfer-owner", owner, ws_id=ws_id, body={"new_owner_user_id": member, "confirm_slug": slug})
        assert r_no_at.status_code == 401, r_no_at.text
        assert r_no_at.json()["reason_code"] == "REAUTH_REQUIRED"

        # Fresh assertion (iat=now) WITH stale auth_time (now - 600) MUST fail 401 REAUTH_REQUIRED!
        r_stale_at = _req(
            "POST",
            f"/v1/workspaces/{ws_id}/transfer-owner",
            owner,
            ws_id=ws_id,
            body={"new_owner_user_id": member, "confirm_slug": slug},
            auth_time=int(time.time()) - 600,
        )
        assert r_stale_at.status_code == 401, r_stale_at.text
        assert r_stale_at.json()["reason_code"] == "REAUTH_REQUIRED"

        # Fresh assertion WITH genuinely recent auth_time (now - 10) MUST succeed!
        r_ok = _req(
            "POST",
            f"/v1/workspaces/{ws_id}/transfer-owner",
            owner,
            ws_id=ws_id,
            body={"new_owner_user_id": member, "confirm_slug": slug},
            auth_time=int(time.time()) - 10,
        )
        assert r_ok.status_code == 200, r_ok.text
        assert r_ok.json()["new_owner_user_id"] == member
    finally:
        for k in ("AXIARA_AUTH_MODE", "AXIARA_BRIDGE_ISSUER", "AXIARA_BRIDGE_AUDIENCE", "AXIARA_BRIDGE_ASSERTION_KEYS", "AXIARA_BRIDGE_ACTIVE_KID"):
            os.environ.pop(k, None)
        reset_settings_cache()


# ---------------------------------------------------------------------------
# Gap 2 (P0): Require Shield clearance & eliminate direct prod fallback
# ---------------------------------------------------------------------------

@pytest.mark.asyncio
async def test_g2_gateway_requires_clearance_token_unconditionally() -> None:
    settings = Settings(
        _env_file=None,
        env="test",
        deepseek_api_key="sk-test-placeholder-0000000000",
        gateway_shared_secret="g" * 40,
    )
    called = {"n": 0}

    def handler(_req: httpx.Request) -> httpx.Response:
        called["n"] += 1
        return httpx.Response(200, json={"model": "deepseek-chat", "usage": {"total_tokens": 10}, "choices": []})

    gw = ProviderEgressGateway(settings, transport=httpx.MockTransport(handler))
    env = project_math_task(
        task_kind="algebra_repair",
        policy_version=1,
        variable="x",
        parameters=["a"],
        predicate_expr="a*x = 1",
    )
    with pytest.raises(PolicyDeniedError) as exc:
        await gw.forward(
            raw_envelope=env.model_dump(mode="json"),
            shared_secret=settings.gateway_shared_secret,
            response_model=AlgebraRepairProposal,
            response_schema_hint="{}",
            clearance_token=None,
        )
    assert exc.value.reason_code == "GATEWAY_CLEARANCE_REQUIRED"
    assert called["n"] == 0

    # Staging/production API/worker MUST refuse direct provider calls when provider_gateway_url is unset!
    with pytest.raises(PolicyDeniedError) as remote_exc:
        staging_no_gw = Settings(
            _env_file=None,
            env="staging",
            enable_dev_auth=False,
            auth_mode="bridge",
            signing_secret="a" * 40,
            gateway_shared_secret="b" * 40,
            gateway_quota_backend="postgres",
            bridge_issuer="https://worker.axiara.example",
            bridge_audience="axiara-python-api",
            bridge_assertion_keys=json.dumps({"k1": "s" * 40}),
            bridge_active_kid="k1",
            provider_gateway_url="",
        )
        ProviderEgressGateway(staging_no_gw)
    assert remote_exc.value.reason_code == "GATEWAY_REMOTE_REQUIRED"


def test_g2_production_api_forbids_direct_provider_key_and_missing_gateway_url() -> None:
    # Missing provider_gateway_url in production MUST fail Settings validation
    with pytest.raises(ValueError, match="provider_gateway_url"):
        Settings(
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
            database_url="postgresql+psycopg://axiara_app:pw@db.internal:5432/axiara",
            bridge_issuer="https://worker.axiara.example",
            bridge_audience="axiara-python-api",
            bridge_assertion_keys=json.dumps({"k1": "s" * 40}),
            bridge_active_kid="k1",
            provider_gateway_url="",
        )

    # Holding DeepSeek API key in production API/worker MUST fail Settings validation
    with pytest.raises(ValueError, match="deepseek_api_key"):
        Settings(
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
            deepseek_api_key="sk-should-only-live-in-gateway-000000",
            database_url="postgresql+psycopg://axiara_app:pw@db.internal:5432/axiara",
            bridge_issuer="https://worker.axiara.example",
            bridge_audience="axiara-python-api",
            bridge_assertion_keys=json.dumps({"k1": "s" * 40}),
            bridge_active_kid="k1",
        )


# ---------------------------------------------------------------------------
# Gap 3 (P1): Dedicated minimal GatewaySettings & real HTTP forwarding test
# ---------------------------------------------------------------------------

def test_g3_minimal_gateway_settings_and_real_forwarding(test_db_urls: tuple[str, str]) -> None:
    from axiara.reason.gateway_config import GatewaySettings
    from axiara.reason.gateway_service import create_gateway_app

    _, app_url = test_db_urls
    # Construct ONLY the minimal env vars that docker-compose.yml passes to `egress-gateway`!
    gs = GatewaySettings(
        _env_file=None,
        env="staging",
        database_url=app_url,
        gateway_quota_backend="postgres",
        gateway_shared_secret="g" * 40,
        deepseek_api_key="sk-gateway-only-placeholder-000000",
        deepseek_base_url="https://api.deepseek.com",
    )
    assert gs.gateway_quota_backend == "postgres"
    assert gs.deepseek_configured is True

    # Also validate production mode passes with NO signing_secret/oidc_jwks_url/bridge_keys/checker_runner_url!
    gs_prod = GatewaySettings(
        _env_file=None,
        env="production",
        database_url="postgresql+psycopg://axiara_app:pw@db.internal:5432/axiara",
        gateway_quota_backend="postgres",
        gateway_shared_secret="g" * 40,
        deepseek_api_key="sk-gateway-only-placeholder-000000",
        deepseek_base_url="https://api.deepseek.com",
    )
    assert gs_prod.env == "production"

    # Real HTTP forwarding through gateway_service app with mocked upstream DeepSeek transport!
    captured: list[dict] = []

    def mock_deepseek(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "deepseek-chat",
                "usage": {"total_tokens": 42},
                "choices": [
                    {
                        "finish_reason": "stop",
                        "message": {
                            "content": json.dumps(
                                {
                                    "proposal_kind": "algebra_repair",
                                    "rationale_code": "GUARD_ZERO",
                                    "branches": [{"guard": "a != 0", "solution_expr": "1/a", "kind": "expression"}],
                                    "assumptions": ["a != 0"],
                                }
                            )
                        },
                    }
                ],
            },
        )

    app = create_gateway_app(settings_override=gs, transport=httpx.MockTransport(mock_deepseek))
    client = TestClient(app)

    env = project_math_task(
        task_kind="algebra_repair",
        policy_version=1,
        variable="x",
        parameters=["a"],
        predicate_expr="a*x = 1",
    )
    raw = env.model_dump(mode="json")

    # Missing clearance -> 403 GATEWAY_CLEARANCE_REQUIRED (DeepSeek NOT called)
    r_no_tok = client.post(
        "/v1/forward",
        headers={"X-Axiara-Gateway-Secret": gs.gateway_shared_secret},
        json={"envelope": raw, "response_model": "algebra_repair", "response_schema_hint": "{}", "rate_key": f"gw:{uuid4().hex}"},
    )
    assert r_no_tok.status_code == 403, r_no_tok.text
    assert r_no_tok.json()["reason_code"] == "GATEWAY_CLEARANCE_REQUIRED"
    assert len(captured) == 0

    # Valid clearance -> 200 forwarded cleanly through real FastAPI route -> shared PG quota -> mock DeepSeek
    clearance = issue_shield_clearance_token(
        secret=gs.gateway_shared_secret,
        policy_version=1,
        classification="public",
        payload_sha256=sha256_canonical(raw),
    )
    r_ok = client.post(
        "/v1/forward",
        headers={"X-Axiara-Gateway-Secret": gs.gateway_shared_secret},
        json={
            "envelope": raw,
            "response_model": "algebra_repair",
            "response_schema_hint": "{}",
            "clearance_token": clearance,
            "rate_key": f"gw:{uuid4().hex}",
        },
    )
    assert r_ok.status_code == 200, r_ok.text
    assert r_ok.json()["parsed"]["rationale_code"] == "GUARD_ZERO"
    assert len(captured) == 1

    # Chat forwarding also requires clearance token!
    chat_env = {"policy_version": 1, "history": [], "prompt": "Hello"}
    r_chat_no_tok = client.post(
        "/v1/forward-chat",
        headers={"X-Axiara-Gateway-Secret": gs.gateway_shared_secret},
        json={"envelope": chat_env, "rate_key": f"gw:{uuid4().hex}"},
    )
    assert r_chat_no_tok.status_code == 403
    assert r_chat_no_tok.json()["reason_code"] == "GATEWAY_CLEARANCE_REQUIRED"
