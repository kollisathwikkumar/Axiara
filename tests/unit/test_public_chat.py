"""Public conversation egress requires an explicit policy and a clean full history."""

from types import SimpleNamespace

import httpx
import pytest

from axiara.api.routes import ask
from axiara.config import Settings
from axiara.core.errors import AxiaraError
from axiara.reason.deepseek import DeepSeekAdapter
from axiara.shield.policy import PolicyConfig, evaluate_egress
from axiara.shield.projection import PublicChatEnvelope, PublicChatTurn


def test_public_chat_policy_fails_closed() -> None:
    env = PublicChatEnvelope(
        policy_version=2,
        prompt="Hello",
        history=[PublicChatTurn(role="user", content="alice@example.com")],
    )
    policy = PolicyConfig(version=2, allow_external_inference=True, allow_public_chat=True)
    verdict = evaluate_egress(policy=policy, classification="public", local_only_requested=False, envelope=env)
    assert not verdict.egress_allowed
    assert "ENVELOPE_SCAN_FAILED" in verdict.reason_codes
    clean = PublicChatEnvelope(policy_version=2, prompt="Hello")
    for config, classification in [
        (PolicyConfig(version=2), "public"),
        (PolicyConfig(version=2, allow_external_inference=True), "public"),
        (policy, "restricted"),
        (policy, "internal"),
    ]:
        assert not evaluate_egress(
            policy=config, classification=classification, local_only_requested=False, envelope=clean
        ).egress_allowed
    assert evaluate_egress(
        policy=policy, classification="public", local_only_requested=False, envelope=clean
    ).egress_allowed
    assert not evaluate_egress(
        policy=policy, classification="public", local_only_requested=True, envelope=clean
    ).egress_allowed


@pytest.mark.asyncio
@pytest.mark.parametrize("usage", [None, {"total_tokens": None}, {"total_tokens": "invalid"}, {"total_tokens": -1}])
async def test_chat_invalid_usage_is_bounded(usage: object) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}}], "usage": usage})

    adapter = DeepSeekAdapter(
        Settings(env="test", deepseek_api_key="sk-test-placeholder"),
        transport=httpx.MockTransport(handler),
    )
    result = await adapter.chat_reply(envelope=PublicChatEnvelope(policy_version=1, prompt="Hi"))
    assert result.tokens_used == 0


def test_ask_scans_all_sent_history_and_preserves_provider_failure(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(ask, "require_permission", lambda *_: None)
    # This unit test exercises egress policy, not conversation persistence.
    monkeypatch.setattr(ask, "save_conversation_turn", lambda _db, **kw: kw["response_body"])
    monkeypatch.setattr(
        ask, "load_active_policy",
        lambda *_: PolicyConfig(allow_external_inference=True, allow_public_chat=True),
    )
    sent = []

    async def fail(self, *, raw_envelope, **kwargs):
        sent.append(raw_envelope)
        raise AxiaraError("PROVIDER_HTTP_500", "failed")

    monkeypatch.setattr(ask.ProviderEgressGateway, "forward_chat", fail)
    ctx = SimpleNamespace(role="owner", tenant_id="tenant", principal=SimpleNamespace(user_id="user"), correlation_id="c")
    db = SimpleNamespace(commit=lambda: None)
    monkeypatch.setattr(ask, "log_audit_event", lambda *_args, **_kwargs: None)
    settings = Settings(env="test", deepseek_api_key="sk-test-placeholder")
    history = [ask.ChatTurn(role="user", content="alice@example.com")] + [
        ask.ChatTurn(role="user", content="hello") for _ in range(11)
    ]
    body = ask.AskRequest(prompt="Hello", private_mode=False, history=history)
    result = ask.ask_axiara(body, ctx, settings, db)
    assert not sent
    assert result["privacy"]["egress_allowed"] is False
    body = ask.AskRequest(prompt="Hello", private_mode=False, history=history[1:])
    result = ask.ask_axiara(body, ctx, settings, db)
    assert len(sent) == 1
    assert result["privacy"]["egress_allowed"] is True
    assert result["private_mode"] is False


def test_loaded_policy_preserves_public_chat_opt_in() -> None:
    from axiara.workflow.orchestrator import load_active_policy

    row = SimpleNamespace(
        version=3, allow_external_inference=True, allow_public_chat=True,
        allowed_classifications=["public"], allow_exact_math_coefficients=False,
        allow_abstract_sql_schema=False, retention_days=365,
    )
    db = SimpleNamespace(execute=lambda _: SimpleNamespace(scalar_one_or_none=lambda: row))
    policy = load_active_policy(db, "tenant")
    assert policy.allow_public_chat
    assert evaluate_egress(
        policy=policy, classification="public", local_only_requested=False,
        envelope=PublicChatEnvelope(policy_version=3, prompt="Hello"),
    ).egress_allowed


@pytest.mark.asyncio
async def test_chat_gateway_requires_matching_clearance() -> None:
    from axiara.core.canonical import sha256_canonical
    from axiara.core.errors import PolicyDeniedError
    from axiara.reason.gateway import ProviderEgressGateway, issue_shield_clearance_token

    settings = Settings(env="test", deepseek_api_key="sk-test-placeholder")
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"choices": [{"message": {"content": "Hello"}}]})

    gateway = ProviderEgressGateway(settings, transport=httpx.MockTransport(handler))
    env = PublicChatEnvelope(policy_version=1, prompt="Hi").model_dump(mode="json")
    token = issue_shield_clearance_token(
        secret=settings.gateway_shared_secret, policy_version=1,
        classification="public", payload_sha256=sha256_canonical(env),
    )
    with pytest.raises(PolicyDeniedError):
        await gateway.forward_chat(
            raw_envelope={**env, "prompt": "Changed"},
            shared_secret=settings.gateway_shared_secret, clearance_token=token,
        )
    assert not calls
    reply = await gateway.forward_chat(
        raw_envelope=env, shared_secret=settings.gateway_shared_secret, clearance_token=token,
    )
    assert reply.content == "Hello"
    assert len(calls) == 1
