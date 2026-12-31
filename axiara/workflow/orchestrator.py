"""Bounded DAG orchestrator executing runs through Axiara Shield, Reason, Verify, and Trace.

Security & reliability guarantees:
- Algebra checks ALWAYS run in `run_algebra_isolated` subprocess (stripped env, resource limits, timeout, cancel kill).
- SQL checks ALWAYS run in SQLGlot strict AST allowlist + locked-down DuckDB subprocess + pure-Python oracle.
- Worker execution uses SHORT transactions (`prepare_run_execution` -> lock-free `compute_run_verification` ->
  atomic lease-fenced `finalize_run_execution`), so cancellation never blocks on held row locks!
- Late `cancel_requested` is checked atomically before committing COMPLETED in both algebra and SQL branches.
- Axiara Shield evaluates the actual projected envelope (never blindly skipping projection).
- Axiara Trace validates evidence integrity, manifest signature, and adapter truth ceiling.
"""

from __future__ import annotations

import json
import threading
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any, Literal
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
    Source,
    SourceVersion,
    Task,
)
from axiara.reason.critic import critique_algebra_report, critique_sql_report
from axiara.reason.local_fallback import local_critic_flags
from axiara.shield.audit import record_privacy_decision
from axiara.shield.policy import PolicyConfig, evaluate_egress
from axiara.shield.projection import project_math_task, project_sql_task
from axiara.storage.object_store import ObjectStore
from axiara.trace.evidence import validate_check_result
from axiara.trace.lineage import add_lineage_edge
from axiara.trace.manifests import sign_manifest_with_key
from axiara.verify.algebra.checker import AlgebraCheckReport, SolutionBranch
from axiara.verify.algebra.worker import run_algebra_isolated
from axiara.verify.sql.checker import SqlVerificationReport, verify_sql_claim
from axiara.workflow.leases import verify_active_lease
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events
from axiara.workflow.planner import REGISTERED_TASKS, build_verification_plan
from axiara.workflow.state_machine import TERMINAL_STATES, assert_legal_transition


def _utc_iso() -> str:
    return datetime.now(UTC).isoformat()


def _record_plan_step(
    trace: list[dict[str, Any]],
    *,
    step_id: str,
    task_type: str,
    status: str,
    reason_code: str,
    started_at: str,
    duration_ms: int,
    input_hash: str,
    output_hash: str = "",
    timeout_seconds: int = 0,
    memory_mb: int = 0,
) -> None:
    if task_type not in REGISTERED_TASKS:
        raise ValidationError("PLANNER_UNKNOWN_TASK", f"Task type '{task_type}' is not registered")
    trace.append(
        {
            "step_id": step_id,
            "task_type": task_type,
            "status": status,
            "reason_code": reason_code,
            "started_at": started_at,
            "finished_at": _utc_iso(),
            "duration_ms": max(0, int(duration_ms)),
            "input_hash": input_hash,
            "output_hash": output_hash,
            "timeout_seconds": timeout_seconds,
            "memory_mb": memory_mb,
        }
    )


def _step_budget(plan_dict: dict[str, Any], task_type: str, default_timeout: int, default_mem: int) -> tuple[int, int, str]:
    for s in plan_dict.get("steps", []):
        if s.get("task_type") == task_type:
            return (
                int(s.get("timeout_seconds", default_timeout)),
                int(s.get("memory_mb", default_mem)),
                str(s.get("input_hash", "")),
            )
    return default_timeout, default_mem, ""


@dataclass(frozen=True)
class PreparedRun:
    run_id: UUID
    tenant_id: UUID
    contract_id: UUID
    contract_version: int
    contract_spec_hash: str
    adapter: str
    spec: dict[str, Any]
    local_only: bool
    shield_decision: str
    snapshot_id: UUID | None = None
    snapshot_sha256: str | None = None
    rows: list[dict[str, Any]] | None = None
    plan_dict: dict[str, Any] = field(default_factory=dict)
    step_trace: list[dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ComputeOutcome:
    adapter: str
    duration_ms: int
    cancelled: bool = False
    algebra_report: AlgebraCheckReport | None = None
    algebra_rejection_code: str | None = None
    sql_report: SqlVerificationReport | None = None
    verify_step_trace: list[dict[str, Any]] = field(default_factory=list)


def load_active_policy(db: Session, tenant_id: UUID) -> PolicyConfig:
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
        allow_public_chat=pol.allow_public_chat,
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


def prepare_run_execution(
    db: Session,
    *,
    settings: Settings,
    store: ObjectStore,
    run_id: UUID,
    expected_fencing_token: int | None = None,
) -> tuple[Run, PreparedRun | None]:
    """Short TX phase 1: validate, record Shield decision, load inputs, transition to RUNNING."""
    run = db.execute(
        select(Run).where(Run.id == run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise ValidationError("RUN_NOT_FOUND", "Run not found")

    if RunState(run.state) in TERMINAL_STATES:
        return run, None

    if _check_cancel_and_fence(db, run, expected_fencing_token):
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.CANCELLED, safe_extra={"reason_code": "USER_CANCELLED"})
        db.flush()
        return run, None

    contract = db.get(Contract, run.contract_id)
    if contract is None or contract.tenant_id != run.tenant_id:
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.FAILED, safe_extra={"reason_code": "CONTRACT_MISSING"})
        db.flush()
        return run, None

    # Stage 1: VALIDATING — enforce explicit approval for ALL non-approved states (including draft!)
    step_trace: list[dict[str, Any]] = []
    t_val_s = _utc_iso()
    t_val_m = time.monotonic()
    _transition_run(db, run, RunState.VALIDATING)
    if contract.approval_state in ("draft", "needs_review"):
        run.blocking_reason = "CONTRACT_APPROVAL_REQUIRED"
        _transition_run(db, run, RunState.NEEDS_REVIEW, safe_extra={"reason_code": "CONTRACT_APPROVAL_REQUIRED"})
        db.flush()
        return run, None
    if contract.approval_state in ("rejected", "superseded"):
        code = "CONTRACT_SUPERSEDED" if contract.approval_state == "superseded" else "CONTRACT_REJECTED"
        run.blocking_reason = code
        run.result_status = VerificationStatus.REJECTED.value
        _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": code})
        db.flush()
        return run, None
    if contract.approval_state != "approved":
        run.blocking_reason = "CONTRACT_APPROVAL_REQUIRED"
        _transition_run(db, run, RunState.NEEDS_REVIEW, safe_extra={"reason_code": "CONTRACT_APPROVAL_REQUIRED"})
        db.flush()
        return run, None

    _record_plan_step(
        step_trace,
        step_id="validate_contract",
        task_type="contract.validate",
        status="completed",
        reason_code="CONTRACT_APPROVED",
        started_at=t_val_s,
        duration_ms=int((time.monotonic() - t_val_m) * 1000),
        input_hash=sha256_canonical({"stage": "validate", "contract": contract.spec_hash}),
        output_hash=contract.spec_hash,
        timeout_seconds=5,
        memory_mb=64,
    )

    t_sh_s = _utc_iso()
    t_sh_m = time.monotonic()
    policy = load_active_policy(db, run.tenant_id)
    spec = dict(contract.canonical_spec)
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
    _record_plan_step(
        step_trace,
        step_id="evaluate_shield",
        task_type="shield.evaluate",
        status="completed",
        reason_code=verdict.decision.value,
        started_at=t_sh_s,
        duration_ms=int((time.monotonic() - t_sh_m) * 1000),
        input_hash=sha256_canonical({"stage": "shield", "contract": contract.spec_hash}),
        output_hash=verdict.payload_sha256 or "",
        timeout_seconds=5,
        memory_mb=64,
    )

    # Stage 2: RUNNING
    _transition_run(db, run, RunState.RUNNING, safe_extra={"adapter": contract.adapter})
    db.flush()

    if _check_cancel_and_fence(db, run, expected_fencing_token):
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.CANCELLED, safe_extra={"reason_code": "USER_CANCELLED"})
        db.flush()
        return run, None

    snap_id: UUID | None = None
    snap_sha: str | None = None
    rows: list[dict[str, Any]] | None = None

    if contract.adapter == AdapterKind.SQL.value:
        t_sn_s = _utc_iso()
        t_sn_m = time.monotonic()
        snapshot_id = UUID(spec["snapshot_id"])
        snap = db.get(Snapshot, snapshot_id)
        if snap is None or snap.tenant_id != run.tenant_id or snap.invalidated or snap.approval_state != "approved":
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = "SNAPSHOT_UNAVAILABLE_OR_INVALIDATED"
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "SNAPSHOT_UNAVAILABLE_OR_INVALIDATED"})
            db.flush()
            return run, None
        sv = db.get(SourceVersion, snap.source_version_id)
        src = db.get(Source, sv.source_id) if sv is not None else None
        if src is not None and src.trust_state == "revoked":
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = "SOURCE_REVOKED"
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "SOURCE_REVOKED"})
            db.flush()
            return run, None
        if settings.reject_test_origin_artifacts and snap.origin_kind == "test_synthetic":
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = "TEST_ARTIFACT_DENIED_IN_PROD"
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "TEST_ARTIFACT_DENIED_IN_PROD"})
            db.flush()
            return run, None
        store.assert_tenant_ref(snap.object_ref, str(run.tenant_id))
        snap_bytes = store.get_bytes(snap.object_ref, expected_sha256=snap.sha256)
        snap_data = json.loads(snap_bytes.decode("utf-8"))
        rows = snap_data.get("rows", [])
        snap_id = snap.id
        snap_sha = snap.sha256
        _record_plan_step(
            step_trace,
            step_id="load_snapshot",
            task_type="snapshot.load",
            status="completed",
            reason_code="SNAPSHOT_SHA256_VERIFIED",
            started_at=t_sn_s,
            duration_ms=int((time.monotonic() - t_sn_m) * 1000),
            input_hash=sha256_canonical({"stage": "load_snapshot", "contract": contract.spec_hash, "snapshot": snap_sha}),
            output_hash=snap_sha,
            timeout_seconds=15,
            memory_mb=min(settings.worker_memory_mb, 512),
        )
    elif contract.adapter != AdapterKind.ALGEBRA.value:
        run.result_status = VerificationStatus.REJECTED.value
        _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": "UNSUPPORTED_ADAPTER"})
        db.flush()
        return run, None

    plan = build_verification_plan(
        contract_id=str(contract.id),
        contract_version=contract.version,
        contract_spec_hash=contract.spec_hash,
        adapter=contract.adapter,
        solver_timeout_seconds=settings.solver_timeout_seconds,
        sql_timeout_seconds=settings.sql_timeout_seconds,
        worker_memory_mb=settings.worker_memory_mb,
        snapshot_sha256=snap_sha,
    )
    plan_dict = plan.to_dict()
    plan_dict["execution"] = list(step_trace)
    run.plan_json = plan_dict
    db.flush()

    return (
        run,
        PreparedRun(
            run_id=run.id,
            tenant_id=run.tenant_id,
            contract_id=contract.id,
            contract_version=contract.version,
            contract_spec_hash=contract.spec_hash,
            adapter=contract.adapter,
            spec=spec,
            local_only=run.local_only,
            shield_decision=verdict.decision.value,
            snapshot_id=snap_id,
            snapshot_sha256=snap_sha,
            rows=rows,
            plan_dict=plan_dict,
            step_trace=step_trace,
        ),
    )


def compute_run_verification(
    prepared: PreparedRun,
    *,
    settings: Settings,
    cancel_event: threading.Event | None = None,
) -> ComputeOutcome:
    """Lock-free compute phase: executes planned checker step within recorded budget."""
    spec = prepared.spec
    t0 = time.monotonic()
    started = _utc_iso()
    runner_url = settings.checker_runner_url if settings.sandbox_backend == "remote_runner" else None
    runner_secret = settings.checker_runner_secret if settings.sandbox_backend == "remote_runner" else None
    step_trace: list[dict[str, Any]] = []

    if prepared.adapter == AdapterKind.ALGEBRA.value:
        timeout_s, mem_mb, in_hash = _step_budget(
            prepared.plan_dict, "algebra.verify_isolated", settings.solver_timeout_seconds, settings.worker_memory_mb
        )
        branches = [SolutionBranch(**b) for b in spec["candidate_branches"]]
        try:
            alg_report = run_algebra_isolated(
                variable=spec["variable"],
                parameters=spec.get("parameters", []),
                predicate=spec["predicate"],
                domain_constraints=spec.get("domain_constraints", []),
                candidate_branches=branches,
                timeout_seconds=timeout_s,
                memory_mb=mem_mb,
                cancel_event=cancel_event,
                runner_url=runner_url,
                runner_secret=runner_secret,
            )
        except ValidationError as exc:
            total_ms = int((time.monotonic() - t0) * 1000)
            _record_plan_step(
                step_trace,
                step_id="verify_algebra",
                task_type="algebra.verify_isolated",
                status="rejected",
                reason_code=exc.reason_code,
                started_at=started,
                duration_ms=total_ms,
                input_hash=in_hash,
                timeout_seconds=timeout_s,
                memory_mb=mem_mb,
            )
            return ComputeOutcome(
                adapter="algebra",
                duration_ms=total_ms,
                algebra_rejection_code=exc.reason_code,
                verify_step_trace=step_trace,
            )
        total_ms = int((time.monotonic() - t0) * 1000)
        cancelled = alg_report.reason_code == "RUN_CANCELLED" or (cancel_event is not None and cancel_event.is_set())
        _record_plan_step(
            step_trace,
            step_id="verify_algebra",
            task_type="algebra.verify_isolated",
            status="cancelled" if cancelled else "completed",
            reason_code=alg_report.reason_code,
            started_at=started,
            duration_ms=total_ms,
            input_hash=in_hash,
            output_hash=sha256_canonical({"status": alg_report.status, "reason_code": alg_report.reason_code}),
            timeout_seconds=timeout_s,
            memory_mb=mem_mb,
        )
        if cancelled:
            return ComputeOutcome(adapter="algebra", duration_ms=total_ms, cancelled=True, verify_step_trace=step_trace)
        return ComputeOutcome(
            adapter="algebra", duration_ms=total_ms, algebra_report=alg_report, verify_step_trace=step_trace
        )

    timeout_s, mem_mb, in_hash = _step_budget(
        prepared.plan_dict, "sql.verify_sandboxed", settings.sql_timeout_seconds, min(settings.worker_memory_mb, 512)
    )
    sql_report = verify_sql_claim(
        sql=spec["candidate_sql"],
        table_name=spec["table_name"],
        columns=spec["columns"],
        rows=prepared.rows or [],
        contract_spec=spec,
        timeout_seconds=timeout_s,
        memory_mb=mem_mb,
        cancel_event=cancel_event,
        runner_url=runner_url,
        runner_secret=runner_secret,
    )
    total_ms = int((time.monotonic() - t0) * 1000)
    cancelled = sql_report.reason_code == "RUN_CANCELLED" or (cancel_event is not None and cancel_event.is_set())
    _record_plan_step(
        step_trace,
        step_id="verify_sql",
        task_type="sql.verify_sandboxed",
        status="cancelled" if cancelled else "completed",
        reason_code=sql_report.reason_code,
        started_at=started,
        duration_ms=total_ms,
        input_hash=in_hash,
        output_hash=sha256_canonical({"status": sql_report.status, "reason_code": sql_report.reason_code}),
        timeout_seconds=timeout_s,
        memory_mb=mem_mb,
    )
    if cancelled:
        return ComputeOutcome(adapter="sql", duration_ms=total_ms, cancelled=True, verify_step_trace=step_trace)
    return ComputeOutcome(adapter="sql", duration_ms=total_ms, sql_report=sql_report, verify_step_trace=step_trace)


def _recheck_dependencies_at_commit(db: Session, run: Run, prepared: PreparedRun) -> str | None:
    """Recheck contract & snapshot/source approval state right before committing results."""
    contract = db.execute(
        select(Contract)
        .where(Contract.id == prepared.contract_id, Contract.tenant_id == run.tenant_id)
        .execution_options(populate_existing=True)
    ).scalar_one_or_none()
    if contract is None or contract.spec_hash != prepared.contract_spec_hash:
        return "CONTRACT_MODIFIED_MID_RUN"
    if contract.approval_state != "approved":
        return "CONTRACT_STATE_CHANGED_MID_RUN"

    if prepared.adapter == AdapterKind.SQL.value:
        if prepared.snapshot_id is None:
            return "SNAPSHOT_UNAVAILABLE_OR_INVALIDATED"
        snap = db.execute(
            select(Snapshot)
            .where(Snapshot.id == prepared.snapshot_id, Snapshot.tenant_id == run.tenant_id)
            .execution_options(populate_existing=True)
        ).scalar_one_or_none()
        if (
            snap is None
            or snap.invalidated
            or snap.approval_state != "approved"
            or snap.sha256 != prepared.snapshot_sha256
        ):
            return "SNAPSHOT_INVALIDATED_MID_RUN"
        sv = db.get(SourceVersion, snap.source_version_id)
        src = db.get(Source, sv.source_id) if sv is not None else None
        if src is not None and src.trust_state == "revoked":
            return "SOURCE_REVOKED_MID_RUN"
    return None


def finalize_run_execution(
    db: Session,
    *,
    settings: Settings,
    prepared: PreparedRun,
    outcome: ComputeOutcome,
    expected_fencing_token: int | None = None,
) -> Run:
    """Short TX phase 2: atomically re-check cancellation, lease, dependencies, critic gate, and commit."""
    run = db.execute(
        select(Run).where(Run.id == prepared.run_id).with_for_update()
    ).scalar_one_or_none()
    if run is None:
        raise ValidationError("RUN_NOT_FOUND", "Run not found")

    if RunState(run.state) in TERMINAL_STATES:
        return run

    if _check_cancel_and_fence(db, run, expected_fencing_token) or outcome.cancelled:
        if expected_fencing_token is not None:
            raise StaleLeaseError("RUN_CANCELLED", "Run cancelled before completion commit")
        run.result_status = VerificationStatus.UNKNOWN.value
        _transition_run(db, run, RunState.CANCELLED, safe_extra={"reason_code": "USER_CANCELLED"})
        db.flush()
        return run

    # Recheck dependencies right before commit to prevent stale proofs!
    dep_error = _recheck_dependencies_at_commit(db, run, prepared)
    if dep_error is not None:
        run.result_status = VerificationStatus.REJECTED.value
        run.blocking_reason = dep_error
        _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": dep_error})
        db.flush()
        return run

    spec = prepared.spec
    scope_ref = uuid4()
    scope_hash = sha256_canonical({"contract_hash": prepared.contract_spec_hash, "adapter": prepared.adapter})
    exec_trace: list[dict[str, Any]] = [*prepared.step_trace, *outcome.verify_step_trace]
    plan_dict = dict(prepared.plan_dict or (run.plan_json or {}))
    plan_hash = plan_dict.get("plan_hash")
    signing_keyring = settings.parse_signing_keyring() if settings.enable_manifest_signing else None

    if prepared.adapter == AdapterKind.ALGEBRA.value:
        if outcome.algebra_rejection_code is not None:
            plan_dict["execution"] = exec_trace
            run.plan_json = plan_dict
            run.result_status = VerificationStatus.REJECTED.value
            run.blocking_reason = outcome.algebra_rejection_code
            _transition_run(db, run, RunState.REJECTED, safe_extra={"reason_code": outcome.algebra_rejection_code})
            db.flush()
            return run
        alg_report = outcome.algebra_report
        assert alg_report is not None

        t_cr_s = _utc_iso()
        t_cr_m = time.monotonic()
        critic = local_critic_flags(adapter="algebra", has_denominators=bool(alg_report.denominators))
        critic_report = critique_algebra_report(alg_report)
        merged_flags = sorted(set(critic.risk_flags + critic_report.risk_flags))
        _record_plan_step(
            exec_trace,
            step_id="critic_review",
            task_type="critic.check_obligations",
            status="completed",
            reason_code="CRITIC_COMPLETE" if critic_report.complete else "CRITIC_INCOMPLETE",
            started_at=t_cr_s,
            duration_ms=int((time.monotonic() - t_cr_m) * 1000),
            input_hash=sha256_canonical({"stage": "critic", "contract": prepared.contract_spec_hash}),
            output_hash=sha256_canonical(critic_report.to_dict()),
            timeout_seconds=5,
            memory_mb=64,
        )

        # Gate PROVED_SCOPED strictly on critic_report.complete!
        alg_status: Literal["PROVED_SCOPED", "TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"] = alg_report.status
        alg_reason: str = alg_report.reason_code
        if alg_status == VerificationStatus.PROVED_SCOPED.value and not critic_report.complete:
            alg_status = "UNKNOWN"
            alg_reason = "CRITIC_INCOMPLETE"
        effective_status: Literal["PROVED_SCOPED", "TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"] = alg_status
        effective_reason: str = alg_reason

        _transition_run(db, run, RunState.VERIFYING)
        claim = Claim(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_key="algebra_solution_equivalence",
            scope_ref=scope_ref,
            scope_hash=scope_hash,
            predicate=spec["predicate"],
            canonical_repr=alg_report.canonical_encoding,
            contract_version=prepared.contract_version,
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
                    input_hash=prepared.contract_spec_hash,
                    status=obl.status,
                    reason_code=obl.reason_code,
                    duration_ms=obl.duration_ms,
                    details_json={"witness": obl.witness} if obl.witness else {},
                )
            )

        binding: dict[str, Any] = {
            "binding_version": "axiara-ev-bind-v1",
            "tenant_id": str(run.tenant_id),
            "run_id": str(run.id),
            "claim_id": str(claim.id),
            "scope_ref": str(scope_ref),
            "scope_hash": scope_hash,
            "contract_id": str(prepared.contract_id),
            "contract_version": prepared.contract_version,
            "contract_spec_hash": prepared.contract_spec_hash,
            "input_hash": prepared.contract_spec_hash,
            "checker_version": alg_report.engine_version,
        }
        ev_payload: dict[str, Any] = {
            "adapter": "algebra",
            "status": effective_status,
            "reason_code": effective_reason,
            "engine_version": alg_report.engine_version,
            "binding": binding,
            "denominators": alg_report.denominators,
            "branch_overlaps": alg_report.branch_overlaps,
            "obligations": [o.__dict__ for o in alg_report.obligations],
            "sympy_summary": alg_report.sympy_summary,
            "critic_flags": merged_flags,
            "critic_report": critic_report.to_dict(),
            "plan_hash": plan_hash,
            "plan_execution": list(exec_trace),
            "duration_ms": outcome.duration_ms,
        }
        ev_sig, ev_kid = sign_manifest_with_key(settings, ev_payload)
        ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_id=claim.id,
            evidence_kind="algebra_obligation_bundle",
            content_hash=sha256_canonical(ev_payload),
            scope_ref=scope_ref,
            payload_json=ev_payload,
            manifest_signature=ev_sig,
            signing_key_id=ev_kid,
        )
        db.add(ev)
        db.flush()

        t_ev_s = _utc_iso()
        t_ev_m = time.monotonic()
        validated = CheckResult(
            claim_id=claim.id,
            status=effective_status,
            evidence_refs=[ev.id],
            scope_ref=scope_ref,
            engine_version=alg_report.engine_version,
            reason_code=effective_reason,
        )
        validate_check_result(
            db,
            tenant_id=run.tenant_id,
            adapter="algebra",
            result=validated,
            keyring=signing_keyring,
            require_signature=settings.enable_manifest_signing,
            expected_binding=binding,
        )
        _record_plan_step(
            exec_trace,
            step_id="validate_evidence",
            task_type="evidence.validate",
            status="completed",
            reason_code="EVIDENCE_VALIDATED",
            started_at=t_ev_s,
            duration_ms=int((time.monotonic() - t_ev_m) * 1000),
            input_hash=ev.content_hash,
            output_hash=ev.content_hash,
            timeout_seconds=5,
            memory_mb=64,
        )

        t_ln_s = _utc_iso()
        t_ln_m = time.monotonic()
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=prepared.contract_id,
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
        _record_plan_step(
            exec_trace,
            step_id="commit_lineage",
            task_type="trace.commit_lineage",
            status="completed",
            reason_code="LINEAGE_COMMITTED",
            started_at=t_ln_s,
            duration_ms=int((time.monotonic() - t_ln_m) * 1000),
            input_hash=ev.content_hash,
            output_hash=str(claim.id),
            timeout_seconds=5,
            memory_mb=64,
        )

        plan_dict["execution"] = exec_trace
        run.plan_json = plan_dict
        run.result_status = effective_status
        run.summary_json = {
            "claim_id": str(claim.id),
            "reason_code": effective_reason,
            "denominators": alg_report.denominators,
            "branch_overlaps": alg_report.branch_overlaps,
            "critic_flags": merged_flags,
            "critic_complete": critic_report.complete,
            "plan_hash": plan_hash,
            "local_only": prepared.local_only,
            "shield_decision": prepared.shield_decision,
        }
        _transition_run(db, run, RunState.COMPLETED, safe_extra={"result_status": effective_status})
    else:
        sql_report = outcome.sql_report
        assert sql_report is not None and prepared.snapshot_id is not None and prepared.snapshot_sha256 is not None
        rows = prepared.rows or []
        has_nulls = any(any(v is None for v in r.values()) for r in rows[:200])

        t_cr_s = _utc_iso()
        t_cr_m = time.monotonic()
        critic = local_critic_flags(
            adapter="sql",
            has_null_values=has_nulls,
            has_boundary_dates=bool(spec.get("target_date")),
        )
        critic_report = critique_sql_report(
            sql_report,
            has_null_values=has_nulls,
            has_boundary_dates=bool(spec.get("target_date")),
        )
        merged_flags = sorted(set(critic.risk_flags + critic_report.risk_flags))
        _record_plan_step(
            exec_trace,
            step_id="critic_review",
            task_type="critic.check_obligations",
            status="completed",
            reason_code="CRITIC_COMPLETE" if critic_report.complete else "CRITIC_INCOMPLETE",
            started_at=t_cr_s,
            duration_ms=int((time.monotonic() - t_cr_m) * 1000),
            input_hash=sha256_canonical({"stage": "critic", "snapshot": prepared.snapshot_sha256}),
            output_hash=sha256_canonical(critic_report.to_dict()),
            timeout_seconds=5,
            memory_mb=64,
        )

        # Gate TESTED_SNAPSHOT strictly on critic_report.complete!
        sql_status: Literal["PROVED_SCOPED", "TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"] = sql_report.status
        sql_reason: str = sql_report.reason_code
        if sql_status == VerificationStatus.TESTED_SNAPSHOT.value and not critic_report.complete:
            sql_status = "UNKNOWN"
            sql_reason = "CRITIC_INCOMPLETE"
        effective_status = sql_status
        effective_reason = sql_reason

        _transition_run(db, run, RunState.VERIFYING)
        claim = Claim(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_key="sql_snapshot_equivalence",
            scope_ref=scope_ref,
            scope_hash=scope_hash,
            predicate=spec["candidate_sql"],
            canonical_repr={
                "snapshot_id": str(prepared.snapshot_id),
                "snapshot_sha256": prepared.snapshot_sha256,
                "table_name": spec["table_name"],
                "oracle_kind": spec.get("oracle_kind", "none"),
                "normalized_sql": sql_report.normalized_sql,
            },
            contract_version=prepared.contract_version,
            checker_version=sql_report.engine_version,
            status=VerificationStatus.UNKNOWN.value,
            reason_code="PENDING",
        )
        db.add(claim)
        db.flush()

        sql_input_hash = sha256_canonical({"contract": prepared.contract_spec_hash, "snapshot": prepared.snapshot_sha256})
        db.add(
            CheckRecord(
                tenant_id=run.tenant_id,
                run_id=run.id,
                claim_id=claim.id,
                obligation="independent_oracle_and_adversarial",
                checker_version=sql_report.engine_version,
                config_hash=sha256_canonical({"timeout_s": settings.sql_timeout_seconds}),
                input_hash=sql_input_hash,
                status=effective_status,
                reason_code=effective_reason,
                duration_ms=outcome.duration_ms,
                details_json={"witness": sql_report.witness} if sql_report.witness else {},
            )
        )

        binding = {
            "binding_version": "axiara-ev-bind-v1",
            "tenant_id": str(run.tenant_id),
            "run_id": str(run.id),
            "claim_id": str(claim.id),
            "scope_ref": str(scope_ref),
            "scope_hash": scope_hash,
            "contract_id": str(prepared.contract_id),
            "contract_version": prepared.contract_version,
            "contract_spec_hash": prepared.contract_spec_hash,
            "input_hash": sql_input_hash,
            "checker_version": sql_report.engine_version,
        }
        ev_payload = {
            "adapter": "sql",
            "status": effective_status,
            "reason_code": effective_reason,
            "engine_version": sql_report.engine_version,
            "binding": binding,
            "snapshot_id": str(prepared.snapshot_id),
            "snapshot_sha256": prepared.snapshot_sha256,
            "sql_result_rows": sql_report.sql_result_rows,
            "oracle_result": sql_report.oracle_result,
            "adversarial_results": sql_report.adversarial_results,
            "witness": sql_report.witness,
            "critic_flags": merged_flags,
            "critic_report": critic_report.to_dict(),
            "plan_hash": plan_hash,
            "plan_execution": list(exec_trace),
            "duration_ms": outcome.duration_ms,
        }
        ev_sig, ev_kid = sign_manifest_with_key(settings, ev_payload)
        ev = Evidence(
            tenant_id=run.tenant_id,
            run_id=run.id,
            claim_id=claim.id,
            evidence_kind="sql_oracle_bundle",
            content_hash=sha256_canonical(ev_payload),
            scope_ref=scope_ref,
            payload_json=ev_payload,
            manifest_signature=ev_sig,
            signing_key_id=ev_kid,
        )
        db.add(ev)
        db.flush()

        t_ev_s = _utc_iso()
        t_ev_m = time.monotonic()
        validated = CheckResult(
            claim_id=claim.id,
            status=effective_status,
            evidence_refs=[ev.id],
            scope_ref=scope_ref,
            engine_version=sql_report.engine_version,
            reason_code=effective_reason,
        )
        validate_check_result(
            db,
            tenant_id=run.tenant_id,
            adapter="sql",
            result=validated,
            keyring=signing_keyring,
            require_signature=settings.enable_manifest_signing,
            expected_binding=binding,
        )
        _record_plan_step(
            exec_trace,
            step_id="validate_evidence",
            task_type="evidence.validate",
            status="completed",
            reason_code="EVIDENCE_VALIDATED",
            started_at=t_ev_s,
            duration_ms=int((time.monotonic() - t_ev_m) * 1000),
            input_hash=ev.content_hash,
            output_hash=ev.content_hash,
            timeout_seconds=5,
            memory_mb=64,
        )

        t_ln_s = _utc_iso()
        t_ln_m = time.monotonic()
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=prepared.snapshot_id,
            parent_kind="snapshot",
            child_id=claim.id,
            child_kind="claim",
            relation="computed_over",
        )
        add_lineage_edge(
            db,
            tenant_id=run.tenant_id,
            parent_id=prepared.contract_id,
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
        _record_plan_step(
            exec_trace,
            step_id="commit_lineage",
            task_type="trace.commit_lineage",
            status="completed",
            reason_code="LINEAGE_COMMITTED",
            started_at=t_ln_s,
            duration_ms=int((time.monotonic() - t_ln_m) * 1000),
            input_hash=ev.content_hash,
            output_hash=str(claim.id),
            timeout_seconds=5,
            memory_mb=64,
        )

        plan_dict["execution"] = exec_trace
        run.plan_json = plan_dict
        run.result_status = effective_status
        run.summary_json = {
            "claim_id": str(claim.id),
            "reason_code": effective_reason,
            "snapshot_sha256": prepared.snapshot_sha256,
            "critic_flags": merged_flags,
            "critic_complete": critic_report.complete,
            "plan_hash": plan_hash,
            "local_only": prepared.local_only,
            "shield_decision": prepared.shield_decision,
        }
        if effective_status == VerificationStatus.REJECTED.value:
            run.blocking_reason = effective_reason
        _transition_run(db, run, RunState.COMPLETED, safe_extra={"result_status": effective_status})

    db.flush()
    return run


def execute_run(
    db: Session,
    *,
    settings: Settings,
    store: ObjectStore,
    run_id: UUID,
    expected_fencing_token: int | None = None,
    cancel_event: threading.Event | None = None,
) -> Run:
    """Synchronous convenience wrapper used by `execute_sync=True` API calls."""
    run, prepared = prepare_run_execution(
        db,
        settings=settings,
        store=store,
        run_id=run_id,
        expected_fencing_token=expected_fencing_token,
    )
    if prepared is None:
        return run
    outcome = compute_run_verification(prepared, settings=settings, cancel_event=cancel_event)
    return finalize_run_execution(
        db,
        settings=settings,
        prepared=prepared,
        outcome=outcome,
        expected_fencing_token=expected_fencing_token,
    )
