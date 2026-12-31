"""Axiara Shield positive allowlist projection.

Default-deny: only explicitly allowlisted, typed, syntax-validated fields survive projection.
Structured projections exclude raw documents, rows, identifiers, tenant IDs,
internal URLs and arbitrary free text. Public chat is a separate, explicitly
opted-in path subject to classification and Shield scanning.
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import Field, field_validator

from axiara.core.errors import ValidationError as AxiaraValidationError
from axiara.core.types import StrictModel
from axiara.verify.algebra.parser import parse_formula

_SAFE_IDENT_RE = re.compile(r"^[a-zA-Z][a-zA-Z0-9_]{0,15}$")
_SAFE_OBLIGATION_RE = re.compile(r"^[a-zA-Z0-9_]{1,64}$")
_SAFE_RATIONAL_RE = re.compile(r"^-?\d{1,18}(?:/\d{1,18}|\.\d{1,12})?$")

_DUCKDB_TYPE_MAP: dict[str, Literal["integer", "float", "decimal", "string", "date", "timestamp", "boolean"]] = {
    "integer": "integer",
    "bigint": "integer",
    "smallint": "integer",
    "tinyint": "integer",
    "int": "integer",
    "float": "float",
    "double": "float",
    "real": "float",
    "decimal": "decimal",
    "numeric": "decimal",
    "string": "string",
    "varchar": "string",
    "text": "string",
    "date": "date",
    "timestamp": "timestamp",
    "boolean": "boolean",
    "bool": "boolean",
}


class AbstractColumnDescriptor(StrictModel):
    """Generic anonymized column capability descriptor (no real row data)."""

    alias: str = Field(pattern=r"^col_\d{1,3}$")
    data_type: Literal["integer", "float", "decimal", "string", "date", "timestamp", "boolean"]
    nullable: bool = True
    unit_category: Literal["none", "temperature", "count", "ratio", "currency", "duration", "distance"] = "none"


class MathPublicProjection(StrictModel):
    """Allowlisted projection for algebra tasks — validates expressions with strict AST grammar."""

    task_kind: Literal["algebra_interpret", "algebra_repair", "algebra_critic"]
    variable: str = Field(pattern=r"^[a-zA-Z][a-zA-Z0-9_]{0,15}$")
    parameters: list[str] = Field(default_factory=list, max_length=8)
    predicate_expr: str = Field(min_length=1, max_length=512)
    domain_constraints: list[str] = Field(default_factory=list, max_length=16)
    failed_obligation: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_]{1,64}$")
    counterexample_summary: dict[str, str] = Field(default_factory=dict)

    @field_validator("parameters")
    @classmethod
    def _validate_parameters(cls, params: list[str]) -> list[str]:
        for p in params:
            if not _SAFE_IDENT_RE.match(p):
                raise ValueError(f"Unsafe parameter identifier '{p}'")
        return params

    @field_validator("predicate_expr")
    @classmethod
    def _validate_predicate_ast(cls, expr: str) -> str:
        try:
            parse_formula(expr)  # Rejects prose, prompt injections, unsupported functions!
        except AxiaraValidationError as exc:
            raise ValueError(exc.message) from exc
        return expr.strip()

    @field_validator("domain_constraints")
    @classmethod
    def _validate_domains_ast(cls, constraints: list[str]) -> list[str]:
        for c in constraints:
            try:
                parse_formula(c)
            except AxiaraValidationError as exc:
                raise ValueError(exc.message) from exc
        return [c.strip() for c in constraints]

    @field_validator("counterexample_summary")
    @classmethod
    def _validate_ce_map(cls, ce: dict[str, str]) -> dict[str, str]:
        if len(ce) > 8:
            raise ValueError("counterexample_summary exceeds 8 entries")
        for k, v in ce.items():
            if not _SAFE_IDENT_RE.match(k):
                raise ValueError(f"Unsafe counterexample key '{k}'")
            if not _SAFE_RATIONAL_RE.match(v.strip()):
                raise ValueError(f"Unsafe counterexample value for '{k}'")
        return {k: v.strip() for k, v in ce.items()}


class SqlAbstractProjection(StrictModel):
    """Allowlisted projection for SQL/data tasks using abstract column aliases."""

    task_kind: Literal["sql_interpret", "sql_repair", "sql_critic"]
    table_alias: str = Field(pattern=r"^tbl_\d{1,2}$")
    columns: list[AbstractColumnDescriptor] = Field(max_length=32)
    dialect: Literal["duckdb"] = "duckdb"
    operation_hint: Literal["count", "sum", "avg", "ratio", "filter", "group_agg"] = "ratio"
    null_policy: Literal["exclude", "error", "include"] = "exclude"
    failed_obligation: str | None = Field(default=None, pattern=r"^[a-zA-Z0-9_]{1,64}$")


class PublicChatTurn(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class PublicChatEnvelope(StrictModel):
    """Explicit opt-in only: public conversational text, not a structured projection."""

    policy_version: int = Field(ge=1)
    history: list[PublicChatTurn] = Field(default_factory=list, max_length=20)
    prompt: str = Field(min_length=1, max_length=4000)


class ApprovedEgressEnvelope(StrictModel):
    """The ONLY payload shape accepted by Axiara Reason's dedicated egress gateway."""

    schema_version: Literal["v1"] = "v1"
    policy_version: int = Field(ge=1)
    adapter: Literal["algebra", "sql"]
    payload: MathPublicProjection | SqlAbstractProjection


def project_math_task(
    *,
    task_kind: Literal["algebra_interpret", "algebra_repair", "algebra_critic"],
    policy_version: int,
    variable: str,
    parameters: list[str],
    predicate_expr: str,
    domain_constraints: list[str] | None = None,
    failed_obligation: str | None = None,
    counterexample_summary: dict[str, str] | None = None,
) -> ApprovedEgressEnvelope:
    if failed_obligation is not None and not _SAFE_OBLIGATION_RE.match(failed_obligation):
        raise ValueError("Unsafe failed_obligation identifier rejected by Axiara Shield")

    clean_ce: dict[str, str] = {}
    if counterexample_summary:
        if len(counterexample_summary) > 8:
            raise ValueError("counterexample_summary exceeds 8 entries")
        for k, v in counterexample_summary.items():
            if not _SAFE_IDENT_RE.match(k) or not _SAFE_RATIONAL_RE.match(str(v).strip()):
                raise ValueError("Unsafe counterexample entry rejected by Axiara Shield")
            clean_ce[k] = str(v).strip()

    return ApprovedEgressEnvelope(
        policy_version=policy_version,
        adapter="algebra",
        payload=MathPublicProjection(
            task_kind=task_kind,
            variable=variable,
            parameters=list(parameters),
            predicate_expr=predicate_expr.strip(),
            domain_constraints=[c.strip() for c in (domain_constraints or [])],
            failed_obligation=failed_obligation,
            counterexample_summary=clean_ce,
        ),
    )


def project_sql_task(
    *,
    task_kind: Literal["sql_interpret", "sql_repair", "sql_critic"],
    policy_version: int,
    real_columns: list[dict[str, object]],
    operation_hint: Literal["count", "sum", "avg", "ratio", "filter", "group_agg"] = "ratio",
    null_policy: Literal["exclude", "error", "include"] = "exclude",
    failed_obligation: str | None = None,
) -> tuple[ApprovedEgressEnvelope, dict[str, str]]:
    """Project real column schema into anonymous col_N aliases (fail closed on >32 cols or unknown types)."""
    if len(real_columns) > 32:
        raise ValueError("Column count exceeds Axiara Shield projection limit of 32")
    if failed_obligation is not None and not _SAFE_OBLIGATION_RE.match(failed_obligation):
        raise ValueError("Unsafe failed_obligation identifier rejected by Axiara Shield")

    descriptors: list[AbstractColumnDescriptor] = []
    alias_to_real: dict[str, str] = {}
    allowed_units = {"none", "temperature", "count", "ratio", "currency", "duration", "distance"}

    for idx, col in enumerate(real_columns):
        alias = f"col_{idx}"
        real_name = str(col.get("name", ""))
        raw_dtype = str(col.get("data_type") or col.get("duckdb_type") or "").lower().split("(", 1)[0].strip()
        mapped_dtype = _DUCKDB_TYPE_MAP.get(raw_dtype)
        if mapped_dtype is None:
            raise ValueError(f"Unrecognized column data_type '{raw_dtype}' rejected by Axiara Shield")
        unit = str(col.get("unit_category", "none")).lower()
        if unit not in allowed_units:
            raise ValueError(f"Unrecognized unit_category '{unit}' rejected by Axiara Shield")
        nullable = bool(col.get("nullable", True))
        descriptors.append(
            AbstractColumnDescriptor(
                alias=alias,
                data_type=mapped_dtype,
                nullable=nullable,
                unit_category=unit,  # type: ignore[arg-type]
            )
        )
        alias_to_real[alias] = real_name

    envelope = ApprovedEgressEnvelope(
        policy_version=policy_version,
        adapter="sql",
        payload=SqlAbstractProjection(
            task_kind=task_kind,
            table_alias="tbl_0",
            columns=descriptors,
            dialect="duckdb",
            operation_hint=operation_hint,
            null_policy=null_policy,
            failed_obligation=failed_obligation,
        ),
    )
    return envelope, alias_to_real
