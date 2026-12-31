"""Unit tests for service assertions, planner DAG, critic, manifest key rotation, rate limiting, and Reason roles."""

from __future__ import annotations

import asyncio
import json
import time
from uuid import uuid4

import httpx
import pytest
from pydantic import ValidationError as PydanticValidationError

from axiara.auth.service_assertion import (
    ReplayCache,
    mint_service_assertion,
    verify_service_assertion,
)
from axiara.config import Settings
from axiara.core.errors import AuthenticationError, RateLimitError, ValidationError
from axiara.reason.critic import critique_algebra_report, critique_sql_report
from axiara.reason.gateway import GatewayRateLimiter, ProviderEgressGateway
from axiara.reason.schemas import AlgebraInterpretProposal, SqlRepairProposal
from axiara.shield.policy import PolicyConfig
from axiara.trace.manifests import (
    sign_manifest_with_key,
    verify_manifest_with_keyring,
)
from axiara.trace.reports import build_report_document, render_report_markdown
from axiara.verify.algebra.checker import ObligationResult, SolutionBranch, verify_algebra_claim
from axiara.verify.sql.checker import SqlVerificationReport
from axiara.workflow.planner import PlanStep, build_verification_plan, validate_plan_dag


def test_service_assertion_verification_rotation_and_replay() -> None:
    s1 = "a" * 40
    s2 = "b" * 40
    settings = Settings(
        env="test",
        bridge_issuer="https://worker.example",
        bridge_audience="axiara-python",
        bridge_assertion_keys=json.dumps({"k1": s1, "k2": s2}),
        bridge_active_kid="k2",
    )
    cache = ReplayCache()
    now = int(time.time())
    tok = mint_service_assertion(
        secret=s1,
        kid="k1",
        issuer="https://worker.example",
        audience="axiara-python",
        user_id="user-1",
        email="u@example.com",
        jti="nonce-1234567890-abcdef",
        ttl_seconds=60,
        now_ts=now,
    )
    principal = verify_service_assertion(tok, settings, replay_cache=cache, now_ts=now)
    assert principal.user_id == "user-1"
    assert principal.auth_method == "service_assertion"

    # Replaying identical nonce fails closed
    with pytest.raises(AuthenticationError) as exc:
        verify_service_assertion(tok, settings, replay_cache=cache, now_ts=now)
    assert exc.value.reason_code == "ASSERTION_REPLAYED"

    # Wrong issuer / audience / expired / unknown kid fail closed
    for bad_kwargs, expected_code in [
        ({"kid": "k999"}, "ASSERTION_UNKNOWN_KID"),
        ({"issuer": "https://evil.example"}, "ASSERTION_ISSUER_MISMATCH"),
        ({"audience": "wrong-aud"}, "ASSERTION_AUDIENCE_MISMATCH"),
    ]:
        bad_tok = mint_service_assertion(
            secret=s2,
            kid=str(bad_kwargs.get("kid", "k2")),
            issuer=str(bad_kwargs.get("issuer", "https://worker.example")),
            audience=str(bad_kwargs.get("audience", "axiara-python")),
            user_id="user-1",
            jti=f"nonce-{uuid4().hex}",
            ttl_seconds=60,
            now_ts=now,
        )
        with pytest.raises(AuthenticationError) as err:
            verify_service_assertion(bad_tok, settings, replay_cache=cache, now_ts=now)
        assert err.value.reason_code == expected_code

    expired = mint_service_assertion(
        secret=s2,
        kid="k2",
        issuer="https://worker.example",
        audience="axiara-python",
        user_id="user-1",
        jti=f"nonce-{uuid4().hex}",
        ttl_seconds=10,
        now_ts=now - 100,
    )
    with pytest.raises(AuthenticationError) as exp_err:
        verify_service_assertion(expired, settings, replay_cache=cache, now_ts=now)
    assert exp_err.value.reason_code == "ASSERTION_EXPIRED"


def test_planner_determinism_and_cycle_rejection() -> None:
    p1 = build_verification_plan(
        contract_id="c1", contract_version=1, contract_spec_hash="h" * 64, adapter="algebra"
    )
    p2 = build_verification_plan(
        contract_id="c1", contract_version=1, contract_spec_hash="h" * 64, adapter="algebra"
    )
    assert p1.plan_hash == p2.plan_hash
    assert [s.task_type for s in p1.steps] == [
        "contract.validate",
        "shield.evaluate",
        "algebra.verify_isolated",
        "critic.check_obligations",
        "evidence.validate",
        "trace.commit_lineage",
    ]

    sql_plan = build_verification_plan(
        contract_id="c2", contract_version=1, contract_spec_hash="s" * 64, adapter="sql", snapshot_sha256="d" * 64
    )
    assert "snapshot.load" in [s.task_type for s in sql_plan.steps]

    with pytest.raises(ValidationError) as unk:
        validate_plan_dag(
            (PlanStep("s1", "shell.exec", (), "a" * 64, 5, 64, "BAD"),)
        )
    assert unk.value.reason_code == "PLANNER_UNKNOWN_TASK"

    with pytest.raises(ValidationError) as cyc:
        validate_plan_dag(
            (
                PlanStep("a", "contract.validate", ("b",), "a" * 64, 5, 64, "X"),
                PlanStep("b", "shield.evaluate", ("a",), "b" * 64, 5, 64, "Y"),
            )
        )
    assert cyc.value.reason_code == "PLANNER_CYCLE_DETECTED"


def test_critic_and_branch_overlap_detection() -> None:
    alg_overlap = verify_algebra_claim(
        variable="x",
        parameters=["a"],
        predicate="x = a",
        domain_constraints=["a = a"],
        candidate_branches=[
            SolutionBranch(guard="a >= 0", kind="expression", solution_expr="a"),
            SolutionBranch(guard="a <= 0", kind="expression", solution_expr="a"),
        ],
        timeout_seconds=5,
    )
    assert alg_overlap.status == "PROVED_SCOPED"
    assert alg_overlap.branch_overlaps == ["branch_0_and_branch_1"]
    crit = critique_algebra_report(alg_overlap)
    assert crit.complete is True
    assert "overlapping_branch_guards" in crit.risk_flags

    # Missing obligation is flagged blocking
    incomplete_report = alg_overlap.__class__(
        status="PROVED_SCOPED",
        reason_code="ALL_OBLIGATIONS_UNSAT",
        engine_version=alg_overlap.engine_version,
        variable="x",
        parameters=[],
        denominators=[],
        obligations=[ObligationResult("lost_solution", "PROVED_SCOPED", "Z3_UNSAT", 0)],
        sympy_summary={},
        canonical_encoding={},
    )
    assert critique_algebra_report(incomplete_report).complete is False

    sql_rep = SqlVerificationReport(
        status="DISPROVED",
        reason_code="ORACLE_MISMATCH",
        engine_version="sql-test",
        normalized_sql="SELECT 1",
        sql_result_rows=[{"v": 2}],
        oracle_result={"result_value": 1},
        adversarial_results=[{"case_name": "empty_denom", "passed": False, "expected": None, "actual": 0}],
        witness={"expected_value": 1, "actual_value": 2},
    )
    sc = critique_sql_report(sql_rep, has_null_values=True)
    assert sc.complete is False
    assert "independent_oracle" in sc.failed_obligations
    assert "empty_denom" in sc.failed_obligations


def test_manifest_key_rotation_and_unsigned_report() -> None:
    s1 = "1" * 40
    s2 = "2" * 40
    settings_v1 = Settings(
        env="test",
        signing_keys=json.dumps({"k1": s1}),
        signing_active_kid="k1",
        enable_manifest_signing=True,
    )
    payload = {"status": "PROVED_SCOPED", "n": 42}
    sig, kid = sign_manifest_with_key(settings_v1, payload)
    assert kid == "k1" and sig is not None

    # After rotating to k2 while retaining k1, old signatures verify cleanly
    ring_rotated = {"k1": s1, "k2": s2}
    assert verify_manifest_with_keyring(ring_rotated, payload, sig, key_id="k1") is True
    assert verify_manifest_with_keyring(ring_rotated, payload, sig, key_id="k2") is False
    assert verify_manifest_with_keyring(ring_rotated, {"status": "DISPROVED"}, sig, key_id="k1") is False

    unsigned = build_report_document(
        run_id="r1",
        tenant_id="t1",
        contract_version=1,
        contract_spec_hash="c" * 64,
        adapter="algebra",
        run_state="COMPLETED",
        result_status="PROVED_SCOPED",
        local_only=True,
        claims=[],
        evidence=[],
        signing_secret=None,
    )
    assert unsigned["manifest"]["signed"] is False
    assert unsigned["manifest_signature"] == ""
    assert b"Unsigned export" in render_report_markdown(unsigned)


def test_gateway_rate_limiter_and_typed_reason_schemas() -> None:
    lim = GatewayRateLimiter(per_minute=2, per_day=5)
    lim.check_and_record("t1", now=10.0)
    lim.check_and_record("t1", now=20.0)
    with pytest.raises(RateLimitError) as exc:
        lim.check_and_record("t1", now=30.0)
    assert exc.value.reason_code == "GATEWAY_RATE_LIMITED"
    lim.check_and_record("t1", now=80.0)  # older call fell out of 60s window

    # Reject unknown/invented fields on typed Reason schemas
    with pytest.raises(PydanticValidationError):
        AlgebraInterpretProposal.model_validate(
            {"proposal_kind": "algebra_interpret", "variable": "x", "status": "PROVED_SCOPED"}
        )
    with pytest.raises(PydanticValidationError):
        SqlRepairProposal.model_validate(
            {"proposal_kind": "sql_repair", "rationale_code": "R", "candidate_sql_template": "SELECT 1", "verified": True}
        )


def test_propose_sql_repair_sends_only_anonymized_aliases() -> None:
    captured: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        captured.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(
            200,
            json={
                "model": "deepseek-chat",
                "usage": {"total_tokens": 50},
                "choices": [
                    {
                        "message": {
                            "content": json.dumps(
                                {
                                    "proposal_kind": "sql_repair",
                                    "rationale_code": "ADD_NULLIF",
                                    "candidate_sql_template": "SELECT SUM(col_0) / NULLIF(COUNT(col_0), 0) FROM tbl_0",
                                    "notes": "Protect denominator",
                                }
                            )
                        }
                    }
                ],
            },
        )

    settings = Settings(
        env="test",
        deepseek_api_key="test-key",
        gateway_shared_secret="g" * 40,
    )
    gw = ProviderEgressGateway(settings, transport=httpx.MockTransport(handler))
    pol = PolicyConfig(
        version=1,
        allow_external_inference=True,
        allowed_classifications=frozenset({"public"}),
        allow_abstract_sql_schema=True,
    )

    from sqlalchemy.orm import Session

    # Verify gateway directly refuses real column leak outside projection
    async def _run() -> None:
        from axiara.reason.gateway import issue_shield_clearance_token
        from axiara.shield.projection import project_sql_task

        env, alias_map = project_sql_task(
            task_kind="sql_repair",
            policy_version=1,
            real_columns=[{"name": "customer_secret_salary", "data_type": "float"}],
        )
        assert alias_map == {"col_0": "customer_secret_salary"}
        raw = env.model_dump(mode="json")
        assert "customer_secret_salary" not in json.dumps(raw)
        from axiara.core.canonical import sha256_canonical

        tok = issue_shield_clearance_token(
            secret=settings.gateway_shared_secret,
            policy_version=1,
            classification="public",
            payload_sha256=sha256_canonical(raw),
        )
        res, _ = await gw.forward(
            raw_envelope=raw,
            shared_secret=settings.gateway_shared_secret,
            response_model=SqlRepairProposal,
            response_schema_hint="{}",
            clearance_token=tok,
            rate_key="tenant:test",
        )
        assert isinstance(res.parsed, SqlRepairProposal)
        assert "customer_secret_salary" not in json.dumps(captured[0])
        assert "col_0" in json.dumps(captured[0])

    _ = (Session, pol)
    asyncio.run(_run())


def test_verify_corrected_answer_prompt_round_trips_guarded_branches() -> None:
    from axiara.reason.interpreter import interpret_user_prompt

    task = interpret_user_prompt(
        "Verify (x^2 - a^2)/(x - a) = b with answer if b != 2*a then x = b - a; if b = 2*a then no solution"
    )
    assert task.kind == "algebra"
    assert len(task.candidate_branches) == 2
    assert task.candidate_branches[0]["guard"] == "b != 2*a"
    assert task.candidate_branches[1]["kind"] == "none"
