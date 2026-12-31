"""Bounded Axiara Reason role orchestration (Interpreter, Critic, Repair Proposer).

Every external call goes through Axiara Shield evaluation AND ProviderEgressGateway
with a signed Shield clearance token.
No model response can ever set a verification status.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy.orm import Session

from axiara.config import Settings
from axiara.core.errors import AuthorizationError, AxiaraError, PolicyDeniedError
from axiara.core.types import PrivacyDecision
from axiara.reason.gateway import ProviderEgressGateway, issue_shield_clearance_token
from axiara.reason.local_fallback import local_critic_flags
from axiara.reason.schemas import (
    AlgebraInterpretProposal,
    AlgebraRepairProposal,
    CriticProposal,
    SqlRepairProposal,
)
from axiara.shield.audit import record_privacy_decision
from axiara.shield.policy import PolicyConfig, ShieldVerdict, evaluate_egress
from axiara.shield.projection import project_math_task, project_sql_task

logger = logging.getLogger("axiara.reason.roles")


@dataclass(frozen=True)
class ProposalOutcome:
    source: str  # "deepseek" | "local_only" | "denied"
    proposal: AlgebraRepairProposal | AlgebraInterpretProposal | SqlRepairProposal | CriticProposal | None
    verdict: ShieldVerdict
    tokens_used: int = 0
    provider_called: bool = False
    error_code: str | None = None
    alias_to_real: dict[str, str] | None = None


async def propose_algebra_repair(
    *,
    db: Session,
    tenant_id: UUID,
    run_id: UUID,
    settings: Settings,
    policy: PolicyConfig,
    classification: str,
    local_only: bool,
    variable: str,
    parameters: list[str],
    predicate_expr: str,
    domain_constraints: list[str],
    failed_obligation: str,
    counterexample_summary: dict[str, str],
    gateway: ProviderEgressGateway | None = None,
) -> ProposalOutcome:
    """Attempt a privacy-checked DeepSeek repair proposal; fail closed on any policy denial."""
    try:
        envelope = project_math_task(
            task_kind="algebra_repair",
            policy_version=policy.version,
            variable=variable,
            parameters=parameters,
            predicate_expr=predicate_expr,
            domain_constraints=domain_constraints,
            failed_obligation=failed_obligation,
            counterexample_summary=counterexample_summary,
        )
    except ValueError as exc:
        logger.warning("Axiara Shield math projection rejected (%s)", type(exc).__name__)
        verdict = evaluate_egress(
            policy=policy,
            classification=classification,
            local_only_requested=local_only,
            envelope=None,
            raw_content_for_scan=predicate_expr,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code="PROJECTION_REJECTED",
        )

    verdict = evaluate_egress(
        policy=policy,
        classification=classification,
        local_only_requested=local_only,
        envelope=envelope,
        raw_content_for_scan={"predicate": predicate_expr, "domains": domain_constraints},
    )
    record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)

    if not verdict.egress_allowed or verdict.payload_sha256 is None:
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code=verdict.reason_codes[0] if verdict.reason_codes else "EGRESS_DENIED",
        )

    gw = gateway or ProviderEgressGateway(settings)
    if not gw.adapter.configured:
        return ProposalOutcome(
            source="local_only",
            proposal=None,
            verdict=verdict,
            error_code="PROVIDER_KEY_MISSING",
        )

    clearance = issue_shield_clearance_token(
        secret=settings.gateway_shared_secret,
        policy_version=policy.version,
        classification=classification,
        payload_sha256=verdict.payload_sha256,
    )

    try:
        result, _sha = await gw.forward(
            raw_envelope=envelope.model_dump(mode="json"),
            shared_secret=settings.gateway_shared_secret,
            response_model=AlgebraRepairProposal,
            response_schema_hint=(
                '{"proposal_kind":"algebra_repair","rationale_code":"str",'
                '"branches":[{"guard":"str","solution_expr":"str|null","kind":"expression|none|all_reals|predicate"}],'
                '"assumptions":["str"]}'
            ),
            clearance_token=clearance,
        )
        if not isinstance(result.parsed, AlgebraRepairProposal):
            raise AxiaraError("PROVIDER_MALFORMED_OUTPUT", "Unexpected proposal schema", status_code=502)
        return ProposalOutcome(
            source="deepseek",
            proposal=result.parsed,
            verdict=verdict,
            tokens_used=result.tokens_used,
            provider_called=True,
        )
    except (AuthorizationError, PolicyDeniedError) as exc:
        # NEVER silently downgrade gateway auth or policy rejections to local_only!
        denied_verdict = ShieldVerdict(
            decision=PrivacyDecision.DENIED,
            egress_allowed=False,
            policy_version=policy.version,
            classification=classification,
            reason_codes=(exc.reason_code,),
            detector_hits=tuple(exc.details.get("hits", ())),
            payload_sha256=verdict.payload_sha256,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=denied_verdict)
        logger.error("Provider gateway denied request reason_code=%s", exc.reason_code)
        raise
    except AxiaraError as exc:
        logger.warning("Provider call failed transiently reason_code=%s", exc.reason_code)
        return ProposalOutcome(
            source="local_only",
            proposal=None,
            verdict=verdict,
            provider_called=True,
            error_code=exc.reason_code,
        )


def run_local_critic(
    *,
    adapter: str,
    has_denominators: bool = False,
    has_null_values: bool = False,
    has_duplicate_keys: bool = False,
    has_boundary_dates: bool = False,
) -> CriticProposal:
    return local_critic_flags(
        adapter=adapter,
        has_denominators=has_denominators,
        has_null_values=has_null_values,
        has_duplicate_keys=has_duplicate_keys,
        has_boundary_dates=has_boundary_dates,
    )


async def propose_algebra_interpret(
    *,
    db: Session,
    tenant_id: UUID,
    run_id: UUID | None,
    settings: Settings,
    policy: PolicyConfig,
    classification: str,
    local_only: bool,
    variable: str,
    parameters: list[str],
    predicate_expr: str,
    domain_constraints: list[str] | None = None,
    gateway: ProviderEgressGateway | None = None,
) -> ProposalOutcome:
    """Ask DeepSeek to identify assumptions/ambiguities via a strict typed math projection."""
    domains = list(domain_constraints or [])
    try:
        envelope = project_math_task(
            task_kind="algebra_interpret",
            policy_version=policy.version,
            variable=variable,
            parameters=parameters,
            predicate_expr=predicate_expr,
            domain_constraints=domains,
        )
    except ValueError:
        verdict = evaluate_egress(
            policy=policy,
            classification=classification,
            local_only_requested=local_only,
            envelope=None,
            raw_content_for_scan=predicate_expr,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code="PROJECTION_REJECTED",
        )

    verdict = evaluate_egress(
        policy=policy,
        classification=classification,
        local_only_requested=local_only,
        envelope=envelope,
        raw_content_for_scan={"predicate": predicate_expr, "domains": domains},
    )
    record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)
    if not verdict.egress_allowed or verdict.payload_sha256 is None:
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code=verdict.reason_codes[0] if verdict.reason_codes else "EGRESS_DENIED",
        )

    gw = gateway or ProviderEgressGateway(settings)
    if not gw.adapter.configured:
        return ProposalOutcome(source="local_only", proposal=None, verdict=verdict, error_code="PROVIDER_KEY_MISSING")

    clearance = issue_shield_clearance_token(
        secret=settings.gateway_shared_secret,
        policy_version=policy.version,
        classification=classification,
        payload_sha256=verdict.payload_sha256,
    )
    try:
        result, _sha = await gw.forward(
            raw_envelope=envelope.model_dump(mode="json"),
            shared_secret=settings.gateway_shared_secret,
            response_model=AlgebraInterpretProposal,
            response_schema_hint=(
                '{"proposal_kind":"algebra_interpret","variable":"str",'
                '"parameters":["str"],"domain_constraints":["str"],"ambiguities":["str"]}'
            ),
            clearance_token=clearance,
            rate_key=f"tenant:{tenant_id}",
        )
        if not isinstance(result.parsed, AlgebraInterpretProposal):
            raise AxiaraError("PROVIDER_MALFORMED_OUTPUT", "Unexpected proposal schema", status_code=502)
        return ProposalOutcome(
            source="deepseek",
            proposal=result.parsed,
            verdict=verdict,
            tokens_used=result.tokens_used,
            provider_called=True,
        )
    except (AuthorizationError, PolicyDeniedError) as exc:
        denied_verdict = ShieldVerdict(
            decision=PrivacyDecision.DENIED,
            egress_allowed=False,
            policy_version=policy.version,
            classification=classification,
            reason_codes=(exc.reason_code,),
            detector_hits=tuple(exc.details.get("hits", ())),
            payload_sha256=verdict.payload_sha256,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=denied_verdict)
        raise
    except AxiaraError as exc:
        return ProposalOutcome(
            source="local_only",
            proposal=None,
            verdict=verdict,
            provider_called=True,
            error_code=exc.reason_code,
        )


async def propose_sql_repair(
    *,
    db: Session,
    tenant_id: UUID,
    run_id: UUID,
    settings: Settings,
    policy: PolicyConfig,
    classification: str,
    local_only: bool,
    real_columns: list[dict[str, object]],
    operation_hint: str = "ratio",
    null_policy: str = "exclude",
    failed_obligation: str | None = None,
    gateway: ProviderEgressGateway | None = None,
) -> ProposalOutcome:
    """Request a SQL repair template using ONLY anonymized `col_N` / `tbl_0` schema aliases."""
    try:
        envelope, alias_map = project_sql_task(
            task_kind="sql_repair",
            policy_version=policy.version,
            real_columns=real_columns,
            operation_hint=operation_hint,  # type: ignore[arg-type]
            null_policy=null_policy,  # type: ignore[arg-type]
            failed_obligation=failed_obligation,
        )
    except ValueError:
        verdict = evaluate_egress(
            policy=policy,
            classification=classification,
            local_only_requested=local_only,
            envelope=None,
            raw_content_for_scan=real_columns,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code="PROJECTION_REJECTED",
        )

    verdict = evaluate_egress(
        policy=policy,
        classification=classification,
        local_only_requested=local_only,
        envelope=envelope,
    )
    record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=verdict)
    if not verdict.egress_allowed or verdict.payload_sha256 is None:
        return ProposalOutcome(
            source="local_only" if local_only else "denied",
            proposal=None,
            verdict=verdict,
            error_code=verdict.reason_codes[0] if verdict.reason_codes else "EGRESS_DENIED",
        )

    gw = gateway or ProviderEgressGateway(settings)
    if not gw.adapter.configured:
        return ProposalOutcome(source="local_only", proposal=None, verdict=verdict, error_code="PROVIDER_KEY_MISSING")

    clearance = issue_shield_clearance_token(
        secret=settings.gateway_shared_secret,
        policy_version=policy.version,
        classification=classification,
        payload_sha256=verdict.payload_sha256,
    )
    try:
        result, _sha = await gw.forward(
            raw_envelope=envelope.model_dump(mode="json"),
            shared_secret=settings.gateway_shared_secret,
            response_model=SqlRepairProposal,
            response_schema_hint=(
                '{"proposal_kind":"sql_repair","rationale_code":"str",'
                '"candidate_sql_template":"str","notes":"str"}'
            ),
            clearance_token=clearance,
            rate_key=f"tenant:{tenant_id}",
        )
        if not isinstance(result.parsed, SqlRepairProposal):
            raise AxiaraError("PROVIDER_MALFORMED_OUTPUT", "Unexpected proposal schema", status_code=502)
        return ProposalOutcome(
            source="deepseek",
            proposal=result.parsed,
            verdict=verdict,
            tokens_used=result.tokens_used,
            provider_called=True,
            alias_to_real=alias_map,
        )
    except (AuthorizationError, PolicyDeniedError) as exc:
        denied_verdict = ShieldVerdict(
            decision=PrivacyDecision.DENIED,
            egress_allowed=False,
            policy_version=policy.version,
            classification=classification,
            reason_codes=(exc.reason_code,),
            detector_hits=tuple(exc.details.get("hits", ())),
            payload_sha256=verdict.payload_sha256,
        )
        record_privacy_decision(db, tenant_id=tenant_id, run_id=run_id, verdict=denied_verdict)
        raise
    except AxiaraError as exc:
        return ProposalOutcome(
            source="local_only",
            proposal=None,
            verdict=verdict,
            provider_called=True,
            error_code=exc.reason_code,
        )
