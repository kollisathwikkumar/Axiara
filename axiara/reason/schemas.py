"""Strict untrusted output schemas for Axiara Reason proposals.

Model proposals NEVER carry verification verdicts or tool authorization.
"""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from axiara.core.types import StrictModel


class GuardedBranchProposal(StrictModel):
    guard: str = Field(min_length=1, max_length=256)
    solution_expr: str | None = Field(default=None, max_length=256)
    kind: Literal["expression", "none", "all_reals", "predicate"] = "expression"


class AlgebraRepairProposal(StrictModel):
    proposal_kind: Literal["algebra_repair"] = "algebra_repair"
    rationale_code: str = Field(min_length=1, max_length=64)
    branches: list[GuardedBranchProposal] = Field(min_length=1, max_length=12)
    assumptions: list[str] = Field(default_factory=list, max_length=12)


class AlgebraInterpretProposal(StrictModel):
    proposal_kind: Literal["algebra_interpret"] = "algebra_interpret"
    variable: str = Field(min_length=1, max_length=16)
    parameters: list[str] = Field(default_factory=list, max_length=8)
    domain_constraints: list[str] = Field(default_factory=list, max_length=16)
    ambiguities: list[str] = Field(default_factory=list, max_length=16)


class SqlRepairProposal(StrictModel):
    proposal_kind: Literal["sql_repair"] = "sql_repair"
    rationale_code: str = Field(min_length=1, max_length=64)
    candidate_sql_template: str = Field(min_length=1, max_length=2048)
    notes: str = Field(default="", max_length=512)


class CriticProposal(StrictModel):
    proposal_kind: Literal["critic"] = "critic"
    suspected_edge_cases: list[str] = Field(default_factory=list, max_length=16)
    risk_flags: list[str] = Field(default_factory=list, max_length=16)
