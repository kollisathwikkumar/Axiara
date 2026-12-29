"""Explicit run state machine with legal transition enforcement."""

from __future__ import annotations

from axiara.core.errors import ConflictError
from axiara.core.types import RunState

LEGAL_TRANSITIONS: dict[RunState, frozenset[RunState]] = {
    RunState.QUEUED: frozenset({RunState.VALIDATING, RunState.CANCELLED, RunState.FAILED}),
    RunState.VALIDATING: frozenset({RunState.NEEDS_REVIEW, RunState.RUNNING, RunState.REJECTED, RunState.CANCELLED, RunState.FAILED}),
    RunState.NEEDS_REVIEW: frozenset({RunState.QUEUED, RunState.REJECTED, RunState.CANCELLED}),
    RunState.RUNNING: frozenset({RunState.VERIFYING, RunState.COMPLETED, RunState.REJECTED, RunState.FAILED, RunState.CANCELLED}),
    RunState.VERIFYING: frozenset({RunState.COMPLETED, RunState.FAILED, RunState.CANCELLED}),
    RunState.COMPLETED: frozenset(),
    RunState.REJECTED: frozenset(),
    RunState.FAILED: frozenset(),
    RunState.CANCELLED: frozenset(),
}


TERMINAL_STATES: frozenset[RunState] = frozenset(
    {RunState.COMPLETED, RunState.REJECTED, RunState.FAILED, RunState.CANCELLED}
)


def assert_legal_transition(current: str | RunState, target: str | RunState) -> None:
    cur = RunState(current)
    tgt = RunState(target)
    if tgt not in LEGAL_TRANSITIONS[cur]:
        raise ConflictError(
            reason_code="ILLEGAL_STATE_TRANSITION",
            message=f"Cannot transition run from '{cur.value}' to '{tgt.value}'",
        )
