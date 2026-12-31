"""Strict typed contract specifications for Algebra and SQL verification."""

from __future__ import annotations

from typing import Literal

from pydantic import Field

from axiara.core.types import StrictModel, StrictUUID


class AlgebraBranchSpec(StrictModel):
    guard: str = Field(min_length=1, max_length=256)
    kind: Literal["expression", "none", "all_reals", "predicate"] = "expression"
    solution_expr: str | None = Field(default=None, max_length=256)


class AlgebraContractSpec(StrictModel):
    adapter: Literal["algebra"] = "algebra"
    variable: str = Field(pattern=r"^[A-Za-z][A-Za-z0-9_]{0,15}$")
    parameters: list[str] = Field(default_factory=list, max_length=8)
    predicate: str = Field(min_length=1, max_length=512)
    domain_constraints: list[str] = Field(default_factory=list, max_length=16)
    candidate_branches: list[AlgebraBranchSpec] = Field(min_length=1, max_length=16)
    assumptions: list[str] = Field(default_factory=list, max_length=16)


class SqlColumnSpec(StrictModel):
    name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")
    duckdb_type: Literal["BIGINT", "INTEGER", "DOUBLE", "DECIMAL(18,4)", "VARCHAR", "DATE", "TIMESTAMP", "BOOLEAN"]


class SqlContractSpec(StrictModel):
    adapter: Literal["sql"] = "sql"
    snapshot_id: StrictUUID
    table_name: str = Field(pattern=r"^[A-Za-z_][A-Za-z0-9_]{0,63}$", default="observations")
    columns: list[SqlColumnSpec] = Field(min_length=1, max_length=64)
    candidate_sql: str = Field(min_length=1, max_length=8192)
    oracle_kind: Literal["ghcn_fraction_exceeding", "ghcn_contract", "generic_metric", "none"] = "none"
    result_column: str = Field(default="", max_length=64)
    tolerance: float = Field(default=1e-6, ge=0.0, le=1.0)
    # Semantics for ambiguity & contract enforcement
    grain: str = Field(default="row", min_length=1, max_length=64)
    units: str = Field(default="", max_length=64)
    null_policy: Literal["exclude", "error", "include"] = "exclude"
    duplicate_policy: Literal["exclude_conflict", "first", "max", "error"] = "exclude_conflict"
    # Optional GHCN-specific fields
    target_date: str | None = Field(default=None, max_length=32)
    station_ids: list[str] | None = Field(default=None, max_length=1000)
    threshold_celsius: float | None = None
    accepted_qflags: list[str] | None = None
    value_unit: str = Field(default="tenths_c", max_length=32)
    metric: Literal["fraction", "count", "avg", "sum", "min", "max"] | None = None
    comparison: Literal[">", ">=", "<", "<=", "=", "!="] | None = None
    element: str | None = Field(default=None, max_length=16)
    threshold_input: float | None = None
    threshold_input_unit: str | None = Field(default=None, max_length=16)
    # Optional generic metric fields
    metric_col: str | None = Field(default=None, max_length=64)
    agg: Literal["count", "sum", "avg", "ratio_gt"] | None = None
    filter_col: str | None = Field(default=None, max_length=64)
    filter_value: str | None = Field(default=None, max_length=128)
    threshold: float | None = None
