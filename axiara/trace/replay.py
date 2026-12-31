"""Deterministic replay runner for Axiara Trace (`python -m axiara.trace.replay`).

Re-loads the pinned contract spec, pinned snapshot artifact bytes (verifying SHA-256),
and checker configuration, then re-executes the isolated verifier and compares the
recomputed verdict, reason code, and obligations against the recorded Claim & Evidence.
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.config import Settings, get_settings
from axiara.core.types import AdapterKind
from axiara.db.models import Claim, Contract, Evidence, Run, Snapshot
from axiara.db.rls import set_tenant_context
from axiara.db.session import session_scope
from axiara.storage.factory import create_object_store
from axiara.storage.object_store import ObjectStore
from axiara.verify.algebra.checker import SolutionBranch
from axiara.verify.algebra.worker import run_algebra_isolated
from axiara.verify.sql.checker import verify_sql_claim


@dataclass(frozen=True)
class ReplayOutcome:
    run_id: str
    adapter: str
    result: str  # "MATCH" | "VERSION_DRIFT" | "MISMATCH" | "INPUT_MISSING"
    recorded_status: str
    recomputed_status: str
    recorded_reason_code: str
    recomputed_reason_code: str
    recorded_checker_version: str
    recomputed_checker_version: str
    contract_spec_hash: str
    snapshot_sha256: str | None = None
    details: dict[str, Any] | None = None

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def replay_run(
    db: Session,
    *,
    settings: Settings,
    store: ObjectStore,
    tenant_id: UUID,
    run_id: UUID,
    expected_contract_hash: str | None = None,
    expected_snapshot_sha256: str | None = None,
) -> ReplayOutcome:
    set_tenant_context(db, tenant_id, "replay-runner")
    run = db.get(Run, run_id)
    if run is None or run.tenant_id != tenant_id:
        return ReplayOutcome(str(run_id), "unknown", "INPUT_MISSING", "", "", "", "RUN_NOT_FOUND", "", "", "")

    contract = db.get(Contract, run.contract_id)
    if contract is None or contract.tenant_id != tenant_id:
        return ReplayOutcome(str(run_id), "unknown", "INPUT_MISSING", run.result_status, "", "", "CONTRACT_NOT_FOUND", "", "", "")

    if expected_contract_hash and contract.spec_hash != expected_contract_hash:
        return ReplayOutcome(
            str(run_id), contract.adapter, "MISMATCH", run.result_status, "", "", "CONTRACT_HASH_MISMATCH", "", "", contract.spec_hash
        )

    claim = db.execute(select(Claim).where(Claim.tenant_id == tenant_id, Claim.run_id == run.id)).scalar_one_or_none()
    ev = db.execute(select(Evidence).where(Evidence.tenant_id == tenant_id, Evidence.claim_id == claim.id)).scalars().first() if claim else None
    recorded_status = claim.status if claim else run.result_status
    recorded_reason = claim.reason_code if claim else str((run.summary_json or {}).get("reason_code", ""))
    recorded_ver = claim.checker_version if claim else ""
    spec = dict(contract.canonical_spec)
    runner_url = settings.checker_runner_url if settings.sandbox_backend == "remote_runner" else None
    runner_secret = settings.checker_runner_secret if settings.sandbox_backend == "remote_runner" else None

    if contract.adapter == AdapterKind.ALGEBRA.value:
        branches = [SolutionBranch(**b) for b in spec["candidate_branches"]]
        report = run_algebra_isolated(
            variable=spec["variable"],
            parameters=spec.get("parameters", []),
            predicate=spec["predicate"],
            domain_constraints=spec.get("domain_constraints", []),
            candidate_branches=branches,
            timeout_seconds=settings.solver_timeout_seconds,
            memory_mb=settings.worker_memory_mb,
            runner_url=runner_url,
            runner_secret=runner_secret,
        )
        ver_drift = bool(recorded_ver and recorded_ver != report.engine_version)
        matched = report.status == recorded_status and report.reason_code == recorded_reason
        outcome = "MATCH" if (matched and not ver_drift) else ("VERSION_DRIFT" if matched else "MISMATCH")
        return ReplayOutcome(
            run_id=str(run.id),
            adapter="algebra",
            result=outcome,
            recorded_status=recorded_status,
            recomputed_status=report.status,
            recorded_reason_code=recorded_reason,
            recomputed_reason_code=report.reason_code,
            recorded_checker_version=recorded_ver,
            recomputed_checker_version=report.engine_version,
            contract_spec_hash=contract.spec_hash,
            details={"evidence_hash": ev.content_hash if ev else None},
        )

    snap_id_raw = spec.get("snapshot_id")
    if not snap_id_raw:
        return ReplayOutcome(str(run.id), "sql", "INPUT_MISSING", recorded_status, "", recorded_reason, "SNAPSHOT_ID_MISSING", recorded_ver, "", contract.spec_hash)
    snap = db.get(Snapshot, UUID(str(snap_id_raw)))
    if snap is None or snap.tenant_id != tenant_id:
        return ReplayOutcome(str(run.id), "sql", "INPUT_MISSING", recorded_status, "", recorded_reason, "SNAPSHOT_NOT_FOUND", recorded_ver, "", contract.spec_hash)
    if expected_snapshot_sha256 and snap.sha256 != expected_snapshot_sha256:
        return ReplayOutcome(str(run.id), "sql", "MISMATCH", recorded_status, "", recorded_reason, "SNAPSHOT_HASH_MISMATCH", recorded_ver, "", contract.spec_hash, snap.sha256)

    store.assert_tenant_ref(snap.object_ref, str(tenant_id))
    snap_bytes = store.get_bytes(snap.object_ref, expected_sha256=snap.sha256)
    rows = json.loads(snap_bytes.decode("utf-8")).get("rows", [])
    sql_report = verify_sql_claim(
        sql=spec["candidate_sql"],
        table_name=spec["table_name"],
        columns=spec["columns"],
        rows=rows,
        contract_spec=spec,
        timeout_seconds=settings.sql_timeout_seconds,
        memory_mb=min(settings.worker_memory_mb, 512),
        runner_url=runner_url,
        runner_secret=runner_secret,
    )
    ver_drift = bool(recorded_ver and recorded_ver != sql_report.engine_version)
    matched = sql_report.status == recorded_status and sql_report.reason_code == recorded_reason
    outcome = "MATCH" if (matched and not ver_drift) else ("VERSION_DRIFT" if matched else "MISMATCH")
    return ReplayOutcome(
        run_id=str(run.id),
        adapter="sql",
        result=outcome,
        recorded_status=recorded_status,
        recomputed_status=sql_report.status,
        recorded_reason_code=recorded_reason,
        recomputed_reason_code=sql_report.reason_code,
        recorded_checker_version=recorded_ver,
        recomputed_checker_version=sql_report.engine_version,
        contract_spec_hash=contract.spec_hash,
        snapshot_sha256=snap.sha256,
        details={"oracle_result": sql_report.oracle_result},
    )


def main() -> int:
    parser = argparse.ArgumentParser(description="Deterministically replay a pinned Axiara verification run.")
    parser.add_argument("--tenant-id", required=True)
    parser.add_argument("--run-id", required=True)
    parser.add_argument("--expected-contract-hash", default=None)
    parser.add_argument("--expected-snapshot-sha256", default=None)
    args = parser.parse_args()

    settings = get_settings()
    store = create_object_store(settings)
    with session_scope() as db:
        res = replay_run(
            db,
            settings=settings,
            store=store,
            tenant_id=UUID(args.tenant_id),
            run_id=UUID(args.run_id),
            expected_contract_hash=args.expected_contract_hash,
            expected_snapshot_sha256=args.expected_snapshot_sha256,
        )
    print(json.dumps(res.to_dict(), indent=2, sort_keys=True))
    return 0 if res.result in ("MATCH", "VERSION_DRIFT") else 1


if __name__ == "__main__":
    raise SystemExit(main())
