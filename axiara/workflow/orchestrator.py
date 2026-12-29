"""Bounded DAG orchestrator executing runs through Axiara Shield, Reason, Verify, and Trace.

Security & reliability guarantees:
- Algebra checks ALWAYS run in `run_algebra_isolated` subprocess (stripped env, resource limits, timeout).
- SQL checks ALWAYS run in SQLGlot strict AST allowlist + locked-down DuckDB subprocess + pure-Python oracle.
- Fencing token validated before AND after solver execution when invoked from a leased worker.
- Late `cancel_requested` checked in BOTH algebra and SQL branches before committing COMPLETED.
- Axiara Shield evaluates the actual projected envelope (never blindly skipping projection).
- Axiara Trace validates evidence integrity, manifest signature, and adapter truth ceiling.
"""

from __future__ import annotations

import json
import time
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.config import Settings
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import StaleLeaseError, ValidationError
from axiara.core.types import AdapterKind, CheckResult, RunState, VerificationStatus
from axiara.db.models import (
    CheckRecord,
    Claim,
    Contract,
    Evidence,
    PrivacyPolicy,
    Run,
    Snapshot,
    Task,
)
from axiara.reason.local_fallback import local_critic_flags
from axiara.shield.audit import record_privacy_decision
from axiara.shield.policy import PolicyConfig, evaluate_egress
from axiara.shield.projection import project_math_task, project_sql_task
from axiara.storage.object_store import LocalObjectStore
from axiara.trace.evidence import validate_check_result
from axiara.trace.lineage import add_lineage_edge
from axiara.trace.manifests import sign_manifest
from axiara.verify.algebra.checker import SolutionBranch
from axiara.verify.algebra.worker import run_algebra_isolated
from axiara.verify.sql.checker import verify_sql_claim
from axiara.workflow.leases import verify_active_lease
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events
from axiara.workflow.state_machine import TERMINAL_STATES, assert_legal_transition


def _load_active_policy(db: Session, tenant_id: UUID) -> PolicyConfig:
    pol = db.execute(
        select(PrivacyPolicy)
        .where(PrivacyPolicy.tenant_id == tenant_id)
        .order_by(PrivacyPolicy.version.desc())
        .limit(1)
    ).scalar_one_or_none()
    if pol is None:
        return PolicyConfig()
    return PolicyConfig(
        version=pol.version,
        allow_external_inference=pol.allow_external_inference,
        allowed_classifications=frozenset(pol.allowed_classifications or ["public"]),
        allow_exact_math_coefficients=pol.allow_exact_math_coefficients,
        allow_abstract_sql_schema=pol.allow_abstract_sql_schema,
        retention_days=pol.retention_days,
    )


def _transition_run(db: Session, run: Run, target: RunState, *, safe_extra: dict[str, Any] | None = None) -> None:
    if RunState(run.state) == target:
        return
    assert_legal_transition(run.state, target)
    run.state = target.value
    payload: dict[str, Any] = {"state": target.value, "result_status": run.result_status}
    if safe_extra:
        payload.update(safe_extra)
    enqueue_outbox_event(
        db,
        tenant_id=run.tenant_id,
        run_id=run.id,
        event_type=f"run.{target.value.lower()}",
        safe_payload=payload,
    )
    relay_outbox_events(db, tenant_id=run.tenant_id, run_id=run.id)


def enqueue_verification_task(db: Session, run: Run, contract: Contract) -> Task:
    task_hash = sha256_canonical({"contract_hash": contract.spec_hash, "candidate": run.candidate_input})
    existing = db.execute(
        select(Task).where(
            Task.tenant_id == run.tenant_id,
            Task.run_id == run.id,
            Task.step == "verify",
            Task.input_hash == task_hash,
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    task = Task(
        tenant_id=run.tenant_id,
        run_id=run.id,
        step="verify",
        input_hash=task_hash,
        payload_json={"contract_id": str(contract.id), "adapter": contract.adapter},
    )
    db.add(task)
    db.flush()
    return task


def _check_cancel_and_fence(
    db: Session,
    run: Run,
    expected_fencing_token: int | None,
) -> bool:
    """Refresh run row; return True if cancelled, raise StaleLeaseError if fenced."""
    if expected_fencing_token is not None:
        verify_active_lease(
            db,
            tenant_id=run.tenant_id,
            run_id=run.id,
            expected_fencing_token=expected_fencing_token,
        )
    db.refresh(run)
    return bool(run.cancel_requested)


def execute_run(
    db: Session,
    *,
    settings: Settings,
    store: LocalObjectStore,
    run_id: UUID,
    expected_fencing_token: int | None = None,
) -> Run:
    """Execute one verification run deterministically end-to-end."""
    run = db.execute(
        select(Run).where(Run.id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise ValidationError("RUN_NOT_FOUND", "Run not found")

    if RunState(run.state) in TERMINAL_STATES:
        return run

    if _check_cancel_and_fence(db, run, expected_fencing_token):
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.CANCELLED, safe_extra={"reason_code": "USER_CANCELLED"})
        db.flush()
        return run

    contract = db.get(Contract, run.contract_id)
    if contract is None or contract.tenant_id != run.tenant_id:
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.FAILED, safe_extra={"reason_code": "CONTRACT_MISSING"})
        db.flush()
        return run

    # Stage 1: VALIDATING
    _transition_run(db, run, RunState.VALIDATING)
    if contract.approval_state == "needs_review":
        run.blocking_reason = "CONTRACT_APPROVAL_REQUIRED"
        _transition_run(db, run, RunState.NEEDS_REVIEW, safe_extra={"reason_code": "CONTRACT_APPROVAL_REQUIRED"})
        db.flush()
        return run
    if contract.approval_state == "rejected":
        run.blocking_reason = "CONTRACT_REJECTED"
        run.result_status = VerificationStatus.REJECTED.value
        _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "CONTRACT_REJECTED"})
        db.flush()
        return run

    # Evaluate Axiara Shield privacy posture against the ACTUAL projected envelope
    policy = _load_active_policy(db, run.tenant_id)
    spec = contract.canonical_spec
    envelope = None
    if not run.local_only:
        try:
            if contract.adapter == AdapterKind.ALGEBRA.value:
                envelope = project_math_task(
                    task_kind="algebra_repair",
                    policy_version=policy.version,
                    variable=spec["variable"],
                    parameters=spec.get("parameters", []),
                    predicate_expr=spec["predicate"],
                    domain_constraints=spec.get("domain_constraints", []),
                )
            elif contract.adapter == AdapterKind.SQL.value:
                envelope, _rev = project_sql_task(
                    task_kind="sql_repair",
                    policy_version=policy.version,
                    real_columns=spec.get("columns", []),
                )
        except ValueError:
            envelope = None

    verdict = evaluate_egress(
        policy=policy,
        classification=contract.classification,
        local_only_requested=run.local_only,
        envelope=envelope,
        raw_content_for_scan=spec.get("predicate") if contract.adapter == AdapterKind.ALGEBRA.value else None,
    )
    record_privacy_decision(db, tenant_id=run.tenant_id, run_id=run.id, verdict=verdict)

    # Stage 2: RUNNING (Axiara Verify deterministic isolated checks)
    _transition_run(db, run, RunState.RUNNING, safe_extra={"adapter": contract.adapter})
    db.flush()

    if _check_cancel_and_fence(db, run, expected_fencing_token):
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.CANCELLED, safe_extra={"reason_code": "USER_CANCELLED"})
        db.flush()
        return run

    scope_ref = uuid4()
    scope_hash = sha256_canonical({"contract_hash": contract.spec_hash, "adapter": contract.adapter})

    if contract.adapter == AdapterKind.ALGEBRA.value:
        branches = [SolutionBranch(**b) for b in spec["candidate_branches"]]
        t0 = time.monotonic()
        try:
            alg_report = run_algebra_isolated(
                variable=spec["variable"],
                parameters=spec.get("parameters", []),
                predicate=spec["predicate"],
                domain_constraints=spec.get("domain_constraints", []),
                candidate_branches=branches,
                timeout_seconds=settings.solver_timeout_seconds,
                memory_mb=settings.worker_memory_mb,
            )
        except ValidationError as exc:
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = exc.reason_code
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": exc.reason_code})
            db.flush()
            return run
        total_ms = int((time.monotonic() - t0) * 1000)

        if _check_cancel_and_fence(db, run, expected_fencing_token):
            raise StaleLeaseError("RUN_CANCELLED", "Run cancelled before completion commit")

        critic = local_critic_flags(
            adapter="algebra",
            has_denominators=bool(alg_report.denominators),
        )

        # Stage 3: VERIFYING (Axiara Trace validates evidence & status ceiling)
        _transition_run(db, run, RunState.VERIFYING)

        claim = Claim(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_key="algebra_solution_equivalence",
            scope_ref=scope_ref,
            scope_hash=scope_hash,
            predicate=spec["predicate"],
            canonical_repr=alg_report.canonical_encoding,
            contract_version=contract.version,
            checker_version=alg_report.engine_version,
            status=VerificationStatus.UNKNOWN.value,
            reason_code="PENDING",
        )
        db.add(claim)
        db.flush()

        for obl in alg_report.obligations:
            db.add(
                CheckRecord(
                    tenant_id=run.tenant_id,
                    run_id=run.id,
                    claim_id=claim.id,
                    obligation=obl.obligation,
                    checker_version=alg_report.engine_version,
                    config_hash=sha256_canonical({"timeout_s": settings.solver_timeout_seconds}),
                    input_hash=contract.spec_hash,
                    status=obl.status,
                    reason_code=obl.reason_code,
                    duration_ms=obl.duration_ms,
                    details_json={"witness": obl.witness} if obl.witness else {},
                )
            )

        ev_payload: dict[str, Any] = {
            "adapter": "algebra",
            "status": alg_report.status,
            "reason_code": alg_report.reason_code,
            "engine_version": alg_report.engine_version,
            "denominators": alg_report.denominators,
            "obligations": [o.__dict__ for o in alg_report.obligations],
            "sympy_summary": alg_report.sympy_summary,
            "critic_flags": critic.risk_flags,
            "duration_ms": total_ms,
        }
        ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_id=claim.id,
            evidence_kind="algebra_obligation_bundle",
            content_hash=sha256_canonical(ev_payload),
            scope_ref=scope_ref,
            payload_json=ev_payload,
            manifest_signature=sign_manifest(settings.signing_secret, ev_payload),
        )
        db.add(ev)
        db.flush()

        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=contract.id,
            parent_kind="contract",
            child_id=claim.id,
            child_kind="claim",
            relation="verified_under",
        )
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=claim.id,
            parent_kind="claim",
            child_id=ev.id,
            child_kind="evidence",
            relation="supported_by",
        )

        validated = CheckResult(
            claim_id=claim.id,
            status=alg_report.status,
            evidence_refs=[ev.id],
            scope_ref=scope_ref,
            engine_version=alg_report.engine_version,
            reason_code=alg_report.reason_code,
        )
        validate_check_result(
            db,
            tenant_id=run.tenant_id,
            adapter="algebra",
            result=validated,
            signing_secret=settings.signing_secret,
        )

        run.result_status = alg_report.status
        run.summary_json = {
            "claim_id": str(claim.id),
            "reason_code": alg_report.reason_code,
            "denominators": alg_report.denominators,
            "critic_flags": critic.risk_flags,
            "local_only": run.local_only,
            "shield_decision": verdict.decision.value,
        }
        _transition_run(db, run, RunState.COMPLETED, safe_extra={"result_status": alg_report.status})

    elif contract.adapter == AdapterKind.SQL.value:
        snapshot_id = UUID(spec["snapshot_id"])
        snap = db.get(Snapshot, snapshot_id)
        if snap is None or snap.tenant_id != run.tenant_id or snap.invalidated or snap.approval_state != "approved":
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = "SNAPSHOT_UNAVAILABLE_OR_INVALIDATED"
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "SNAPSHOT_UNAVAILABLE_OR_INVALIDATED"})
            db.flush()
            return run
        if settings.reject_test_origin_artifacts and snap.origin_kind == "test_synthetic":
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = "TEST_ARTIFACT_DENIED_IN_PROD"
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "TEST_ARTIFACT_DENIED_IN_PROD"})
            db.flush()
            return run

        snap_bytes = store.get_bytes(snap.object_ref, expected_sha256=snap.sha256)
        snap_data = json.loads(snap_bytes.decode("utf-8"))
        rows = snap_data.get("rows", [])

        t0 = time.monotonic()
        sql_report = verify_sql_claim(
            sql=spec["candidate_sql"],
            table_name=spec["table_name"],
            columns=spec["columns"],
            rows=rows,
            contract_spec=spec,
            timeout_seconds=settings.sql_timeout_seconds,
            memory_mb=min(settings.worker_memory_mb, 512),
        )
        total_ms = int((time.monotonic() - t0) * 1000)

        if _check_cancel_and_fence(db, run, expected_fencing_token):
            raise StaleLeaseError("RUN_CANCELLED", "Run cancelled before completion commit")

        has_nulls = any(any(v is None for v in r.values()) for r in rows[:200])
        critic = local_critic_flags(
            adapter="sql",
            has_null_values=has_nulls,
            has_boundary_dates=bool(spec.get("target_date")),
        )

        _transition_run(db, run, RunState.VERIFYING)

        claim = Claim(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_key="sql_snapshot_equivalence",
            scope_ref=scope_ref,
            scope_hash=scope_hash,
            predicate=spec["candidate_sql"],
            canonical_repr={
                "snapshot_id": str(snap.id),
                "snapshot_sha256": snap.sha256,
                "table_name": spec["table_name"],
                "oracle_kind": spec.get("oracle_kind", "none"),
                "normalized_sql": sql_report.normalized_sql,
            },
            contract_version=contract.version,
            checker_version=sql_report.engine_version,
            status=VerificationStatus.UNKNOWN.value,
            reason_code="PENDING",
        )
        db.add(claim)
        db.flush()

        db.add(
            CheckRecord(
                tenant_id=run.tenant_id,
                run_id=run.id,
                claim_id=claim.id,
                obligation="independent_oracle_and_adversarial",
                checker_version=sql_report.engine_version,
                config_hash=sha256_canonical({"timeout_s": settings.sql_timeout_seconds}),
                input_hash=sha256_canonical({"contract": contract.spec_hash, "snapshot": snap.sha256}),
                status=sql_report.status,
                reason_code=sql_report.reason_code,
                duration_ms=total_ms,
                details_json={"witness": sql_report.witness} if sql_report.witness else {},
            )
        )

        ev_payload = {
            "adapter": "sql",
            "status": sql_report.status,
            "reason_code": sql_report.reason_code,
            "engine_version": sql_report.engine_version,
            "snapshot_id": str(snap.id),
            "snapshot_sha256": snap.sha256,
            "sql_result_rows": sql_report.sql_result_rows,
            "oracle_result": sql_report.oracle_result,
            "adversarial_results": sql_report.adversarial_results,
            "witness": sql_report.witness,
            "critic_flags": critic.risk_flags,
            "duration_ms": total_ms,
        }
        ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_id=claim.id,
            evidence_kind="sql_oracle_bundle",
            content_hash=sha256_canonical(ev_payload),
            scope_ref=scope_ref,
            payload_json=ev_payload,
            manifest_signature=sign_manifest(settings.signing_secret, ev_payload),
        )
        db.add(ev)
        db.flush()

        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=snap.id,
            parent_kind="snapshot",
            child_id=claim.id,
            child_kind="claim",
            relation="computed_over",
        )
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=contract.id,
            parent_kind="contract",
            child_id=claim.id,
            child_kind="claim",
            relation="verified_under",
        )
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=claim.id,
            parent_kind="claim",
            child_id=ev.id,
            child_kind="evidence",
            relation="supported_by",
        )

        validated = CheckResult(
            claim_id=claim.id,
            status=sql_report.status,
            evidence_refs=[ev.id],
            scope_ref=scope_ref,
            engine_version=sql_report.engine_version,
            reason_code=sql_report.reason_code,
        )
        validate_check_result(
            db,
            tenant_id=run.tenant_id,
            adapter="sql",
            result=validated,
            signing_secret=settings.signing_secret,
        )

        run.result_status = sql_report.status
        run.summary_json = {
            "claim_id": str(claim.id),
            "reason_code": sql_report.reason_code,
            "snapshot_sha256": snap.sha256,
            "critic_flags": critic.risk_flags,
            "local_only": run.local_only,
            "shield_decision": verdict.decision.value,
        }
        if sql_report.status == VerificationStatus.REJECTED.value:
            run.blocking_reason = sql_report.reason_code
        _transition_run(db, run, RunState.COMPLETED, safe_extra={"result_status": sql_report.status})

    else:
        run.result_status = VerificationStatus.REJECTED.value
        _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "UNSUPPORTED_ADAPTER"})

    db.flush()
    return run
