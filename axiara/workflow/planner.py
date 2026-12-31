"""Deterministic typed verification DAG planner (`axiara/workflow/planner.py`).

Selects only registered checks from approved contracts.
- Same inputs + contract hash + planner version produce the exact same plan and `plan_hash`.
- Rejects cycles, unknown task types, missing dependencies, and unapproved contracts.
- A model can propose intent, never arbitrary executable plan steps.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
from typing import Any

from axiara.core.canonical import sha256_canonical
from axiara.core.errors import ValidationError
from axiara.core.types import AdapterKind

PLANNER_VERSION = "axiara-planner-v1"

REGISTERED_TASKS: frozenset[str] = frozenset(
    {
        "contract.validate",
        "shield.evaluate",
        "snapshot.load",
        "algebra.verify_isolated",
        "sql.verify_sandboxed",
        "critic.check_obligations",
        "evidence.validate",
        "trace.commit_lineage",
    }
)


@dataclass(frozen=True)
class PlanStep:
    step_id: str
    task_type: str
    depends_on: tuple[str, ...]
    input_hash: str
    timeout_seconds: int
    memory_mb: int
    reason_code: str


@dataclass(frozen=True)
class ExecutionPlan:
    planner_version: str
    adapter: str
    contract_id: str
    contract_version: int
    contract_spec_hash: str
    steps: tuple[PlanStep, ...]
    plan_hash: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "planner_version": self.planner_version,
            "adapter": self.adapter,
            "contract_id": self.contract_id,
            "contract_version": self.contract_version,
            "contract_spec_hash": self.contract_spec_hash,
            "plan_hash": self.plan_hash,
            "steps": [
                {
                    **asdict(s),
                    "depends_on": list(s.depends_on),
                }
                for s in self.steps
            ],
        }


def validate_plan_dag(steps: tuple[PlanStep, ...]) -> None:
    """Reject unknown task types, duplicate IDs, missing dependencies, and cycles (Kahn sort)."""
    by_id: dict[str, PlanStep] = {}
    for step in steps:
        if step.task_type not in REGISTERED_TASKS:
            raise ValidationError("PLANNER_UNKNOWN_TASK", f"Task type '{step.task_type}' is not registered")
        if step.step_id in by_id:
            raise ValidationError("PLANNER_DUPLICATE_STEP", f"Duplicate step ID '{step.step_id}'")
        if step.timeout_seconds <= 0 or step.memory_mb <= 0:
            raise ValidationError("PLANNER_INVALID_BUDGET", f"Step '{step.step_id}' requires positive resource limits")
        by_id[step.step_id] = step

    indegree: dict[str, int] = dict.fromkeys(by_id, 0)
    adj: dict[str, list[str]] = {sid: [] for sid in by_id}
    for step in steps:
        for dep in step.depends_on:
            if dep not in by_id:
                raise ValidationError("PLANNER_MISSING_DEPENDENCY", f"Step '{step.step_id}' depends on unknown '{dep}'")
            adj[dep].append(step.step_id)
            indegree[step.step_id] += 1

    queue = deque(sorted(sid for sid, deg in indegree.items() if deg == 0))
    visited = 0
    while queue:
        cur = queue.popleft()
        visited += 1
        for nxt in adj[cur]:
            indegree[nxt] -= 1
            if indegree[nxt] == 0:
                queue.append(nxt)

    if visited != len(by_id):
        raise ValidationError("PLANNER_CYCLE_DETECTED", "Verification plan DAG contains a dependency cycle")


def build_verification_plan(
    *,
    contract_id: str,
    contract_version: int,
    contract_spec_hash: str,
    adapter: str,
    solver_timeout_seconds: int = 30,
    sql_timeout_seconds: int = 30,
    worker_memory_mb: int = 512,
    snapshot_sha256: str | None = None,
) -> ExecutionPlan:
    """Build a deterministic, cycle-free typed DAG plan for an approved contract."""
    if adapter not in (AdapterKind.ALGEBRA.value, AdapterKind.SQL.value):
        raise ValidationError("PLANNER_UNSUPPORTED_ADAPTER", f"No registered plan template for adapter '{adapter}'")

    validate_hash = sha256_canonical({"stage": "validate", "contract": contract_spec_hash})
    shield_hash = sha256_canonical({"stage": "shield", "contract": contract_spec_hash})

    steps: list[PlanStep] = [
        PlanStep(
            step_id="validate_contract",
            task_type="contract.validate",
            depends_on=(),
            input_hash=validate_hash,
            timeout_seconds=5,
            memory_mb=64,
            reason_code="APPROVED_CONTRACT_REQUIRED",
        ),
        PlanStep(
            step_id="evaluate_shield",
            task_type="shield.evaluate",
            depends_on=("validate_contract",),
            input_hash=shield_hash,
            timeout_seconds=5,
            memory_mb=64,
            reason_code="DEFAULT_DENY_EGRESS_CHECK",
        ),
    ]

    if adapter == AdapterKind.ALGEBRA.value:
        verify_hash = sha256_canonical({"stage": "algebra_verify", "contract": contract_spec_hash})
        steps.append(
            PlanStep(
                step_id="verify_algebra",
                task_type="algebra.verify_isolated",
                depends_on=("evaluate_shield",),
                input_hash=verify_hash,
                timeout_seconds=solver_timeout_seconds,
                memory_mb=worker_memory_mb,
                reason_code="ISOLATED_Z3_SYMPY_CHECK",
            )
        )
        verify_id = "verify_algebra"
    else:
        snap_hash = sha256_canonical({"stage": "load_snapshot", "contract": contract_spec_hash, "snapshot": snapshot_sha256 or ""})
        verify_hash = sha256_canonical({"stage": "sql_verify", "contract": contract_spec_hash, "snapshot": snapshot_sha256 or ""})
        steps.extend(
            [
                PlanStep(
                    step_id="load_snapshot",
                    task_type="snapshot.load",
                    depends_on=("evaluate_shield",),
                    input_hash=snap_hash,
                    timeout_seconds=15,
                    memory_mb=min(worker_memory_mb, 512),
                    reason_code="PINNED_APPROVED_SNAPSHOT",
                ),
                PlanStep(
                    step_id="verify_sql",
                    task_type="sql.verify_sandboxed",
                    depends_on=("load_snapshot",),
                    input_hash=verify_hash,
                    timeout_seconds=sql_timeout_seconds,
                    memory_mb=min(worker_memory_mb, 512),
                    reason_code="ISOLATED_DUCKDB_ORACLE_CHECK",
                ),
            ]
        )
        verify_id = "verify_sql"

    critic_hash = sha256_canonical({"stage": "critic", "verify": verify_hash})
    ev_hash = sha256_canonical({"stage": "evidence", "critic": critic_hash})
    lineage_hash = sha256_canonical({"stage": "lineage", "evidence": ev_hash})
    steps.extend(
        [
            PlanStep(
                step_id="critic_review",
                task_type="critic.check_obligations",
                depends_on=(verify_id,),
                input_hash=critic_hash,
                timeout_seconds=5,
                memory_mb=64,
                reason_code="OBLIGATION_COVERAGE_CHECK",
            ),
            PlanStep(
                step_id="validate_evidence",
                task_type="evidence.validate",
                depends_on=("critic_review",),
                input_hash=ev_hash,
                timeout_seconds=5,
                memory_mb=64,
                reason_code="TRUTH_CEILING_AND_HASH_CHECK",
            ),
            PlanStep(
                step_id="commit_lineage",
                task_type="trace.commit_lineage",
                depends_on=("validate_evidence",),
                input_hash=lineage_hash,
                timeout_seconds=5,
                memory_mb=64,
                reason_code="IMMUTABLE_LINEAGE_RECORD",
            ),
        ]
    )

    step_tuple = tuple(steps)
    validate_plan_dag(step_tuple)
    hash_body = {
        "planner_version": PLANNER_VERSION,
        "adapter": adapter,
        "contract_spec_hash": contract_spec_hash,
        "steps": [
            {
                "step_id": s.step_id,
                "task_type": s.task_type,
                "depends_on": list(s.depends_on),
                "input_hash": s.input_hash,
                "timeout_seconds": s.timeout_seconds,
                "memory_mb": s.memory_mb,
            }
            for s in step_tuple
        ],
    }
    return ExecutionPlan(
        planner_version=PLANNER_VERSION,
        adapter=adapter,
        contract_id=contract_id,
        contract_version=contract_version,
        contract_spec_hash=contract_spec_hash,
        steps=step_tuple,
        plan_hash=sha256_canonical(hash_body),
    )
