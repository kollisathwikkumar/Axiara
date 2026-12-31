"""Full SQL verification pipeline combining SQLGlot validation, DuckDB sandbox, and pure-Python oracle."""

from __future__ import annotations

import math
import threading
from dataclasses import dataclass
from typing import Any, Literal

import duckdb
import sqlglot

from axiara.core.errors import ValidationError
from axiara.verify.sql.adversarial import (
    build_ghcn_adversarial_cases,
    build_ghcn_metric_adversarial_cases,
)
from axiara.verify.sql.oracle import (
    OracleResult,
    evaluate_generic_metric,
    evaluate_ghcn_fraction_exceeding,
    evaluate_ghcn_metric,
)
from axiara.verify.sql.parser import validate_readonly_sql
from axiara.verify.sql.sandbox import execute_sql_sandboxed

ENGINE_VERSION = f"axiara-sql-v2/sqlglot-{sqlglot.__version__}/duckdb-{duckdb.__version__}"


@dataclass(frozen=True)
class SqlVerificationReport:
    status: Literal["TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"]
    reason_code: str
    engine_version: str
    normalized_sql: str
    sql_result_rows: list[dict[str, Any]]
    oracle_result: dict[str, Any]
    adversarial_results: list[dict[str, Any]]
    witness: dict[str, Any] | None = None


def _values_match(actual: Any, expected: float | int | None, tolerance: float) -> bool:
    if expected is None:
        return actual is None
    if actual is None:
        return False
    try:
        af = float(actual)
        ef = float(expected)
    except (TypeError, ValueError):
        return False
    if not (math.isfinite(af) and math.isfinite(ef)):
        return False
    return abs(af - ef) <= tolerance


def verify_sql_claim(
    *,
    sql: str,
    table_name: str,
    columns: list[dict[str, str]],
    rows: list[dict[str, Any]],
    contract_spec: dict[str, Any],
    timeout_seconds: int = 15,
    memory_mb: int = 256,
    cancel_event: threading.Event | None = None,
    runner_url: str | None = None,
    runner_secret: str | None = None,
) -> SqlVerificationReport:
    """Validate, execute in isolated DuckDB, compare vs independent pure-Python oracle.

    NOTE: Never returns PROVED_SCOPED — finite snapshot verification is always TESTED_SNAPSHOT
    at most (unless DISPROVED / UNKNOWN / REJECTED).
    """
    col_names = {c["name"] for c in columns}
    try:
        validated = validate_readonly_sql(
            sql,
            allowed_tables={table_name},
            allowed_columns={table_name: col_names},
        )
    except ValidationError as exc:
        return SqlVerificationReport(
            status="REJECTED",
            reason_code=exc.reason_code,
            engine_version=ENGINE_VERSION,
            normalized_sql="",
            sql_result_rows=[],
            oracle_result={},
            adversarial_results=[],
        )

    sb = execute_sql_sandboxed(
        sql=validated.normalized_sql,
        table_name=table_name,
        columns=columns,
        rows=rows,
        timeout_seconds=timeout_seconds,
        memory_mb=memory_mb,
        cancel_event=cancel_event,
        runner_url=runner_url,
        runner_secret=runner_secret,
    )
    if not sb.ok:
        status: Literal["TESTED_SNAPSHOT", "DISPROVED", "UNKNOWN", "REJECTED"] = (
            "UNKNOWN" if sb.is_infra_error else "REJECTED"
        )
        return SqlVerificationReport(
            status=status,
            reason_code=sb.error_code or "SQL_EXECUTION_FAILED",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=[],
            oracle_result={},
            adversarial_results=[],
        )

    raw_tol = contract_spec.get("tolerance")
    tolerance = float(raw_tol) if raw_tol is not None else 1e-6
    oracle_kind = str(contract_spec.get("oracle_kind") or "none")
    result_col = str(contract_spec.get("result_column") or "")
    null_policy = str(contract_spec.get("null_policy") or "exclude")
    duplicate_policy = str(contract_spec.get("duplicate_policy") or "exclude_conflict")

    oracle: OracleResult | None = None
    adversarial_results: list[dict[str, Any]] = []

    try:
        if oracle_kind == "ghcn_fraction_exceeding":
            target_date_raw = contract_spec.get("target_date")
            if not target_date_raw:
                return SqlVerificationReport(
                    status="UNKNOWN",
                    reason_code="MISSING_TARGET_DATE",
                    engine_version=ENGINE_VERSION,
                    normalized_sql=validated.normalized_sql,
                    sql_result_rows=sb.rows,
                    oracle_result={},
                    adversarial_results=[],
                )
            target_date = str(target_date_raw)
            raw_thresh = contract_spec.get("threshold_celsius")
            threshold_c = float(raw_thresh) if raw_thresh is not None else 30.0
            station_list = contract_spec.get("station_ids")
            station_set = {str(s) for s in station_list} if station_list is not None else None
            qflags_list = contract_spec.get("accepted_qflags")
            qflags_set = {str(q) for q in qflags_list} if qflags_list is not None else {""}
            value_unit = str(contract_spec.get("value_unit") or "tenths_c")
            oracle = evaluate_ghcn_fraction_exceeding(
                rows,
                target_date=target_date,
                station_ids=station_set,
                threshold_celsius=threshold_c,
                accepted_qflags=qflags_set,
                value_unit=value_unit,
                duplicate_policy=duplicate_policy,
                null_policy=null_policy,
            )
            for case in build_ghcn_adversarial_cases(
                target_date,
                threshold_c,
                value_unit=value_unit,
                accepted_qflags=qflags_set,
                station_ids=station_set,
                duplicate_policy=duplicate_policy,
                null_policy=null_policy,
            ):
                csb = execute_sql_sandboxed(
                    sql=validated.normalized_sql,
                    table_name=table_name,
                    columns=columns,
                    rows=case.rows,
                    timeout_seconds=min(timeout_seconds, 5),
                    memory_mb=memory_mb,
                    cancel_event=cancel_event,
                    runner_url=runner_url,
                    runner_secret=runner_secret,
                )
                if not csb.ok:
                    adversarial_results.append(
                        {
                            "case_name": case.name,
                            "origin_kind": case.origin_kind,
                            "passed": False,
                            "error_code": csb.error_code or "ADVERSARIAL_EXECUTION_ERROR",
                            "expected": case.expected_value,
                            "actual": None,
                        }
                    )
                    continue
                c_val = None
                if csb.rows:
                    row0 = csb.rows[0]
                    if result_col and result_col in row0:
                        c_val = row0[result_col]
                    elif len(row0) == 1 and not result_col:
                        c_val = next(iter(row0.values()), None)
                passed = _values_match(c_val, case.expected_value, tolerance)
                adversarial_results.append(
                    {
                        "case_name": case.name,
                        "origin_kind": case.origin_kind,
                        "passed": passed,
                        "expected": case.expected_value,
                        "actual": c_val,
                    }
                )
        elif oracle_kind == "ghcn_contract":
            target_date_raw = contract_spec.get("target_date")
            metric_raw = contract_spec.get("metric")
            if not target_date_raw:
                return SqlVerificationReport(
                    status="UNKNOWN",
                    reason_code="MISSING_TARGET_DATE",
                    engine_version=ENGINE_VERSION,
                    normalized_sql=validated.normalized_sql,
                    sql_result_rows=sb.rows,
                    oracle_result={},
                    adversarial_results=[],
                )
            if not metric_raw:
                return SqlVerificationReport(
                    status="UNKNOWN",
                    reason_code="MISSING_METRIC",
                    engine_version=ENGINE_VERSION,
                    normalized_sql=validated.normalized_sql,
                    sql_result_rows=sb.rows,
                    oracle_result={},
                    adversarial_results=[],
                )
            target_date = str(target_date_raw)
            metric = str(metric_raw)
            element = str(contract_spec.get("element") or "TMAX")
            comp_raw = contract_spec.get("comparison")
            comparison = str(comp_raw) if comp_raw is not None else None
            raw_thresh = contract_spec.get("threshold_celsius")
            threshold_opt: float | None = float(raw_thresh) if raw_thresh is not None else None
            station_list = contract_spec.get("station_ids")
            station_set = {str(s) for s in station_list} if station_list is not None else None
            qflags_list = contract_spec.get("accepted_qflags")
            qflags_set = {str(q) for q in qflags_list} if qflags_list is not None else {""}
            value_unit = str(contract_spec.get("value_unit") or "tenths_c")
            oracle = evaluate_ghcn_metric(
                rows,
                target_date=target_date,
                metric=metric,
                element=element,
                comparison=comparison,
                threshold_celsius=threshold_opt,
                station_ids=station_set,
                accepted_qflags=qflags_set,
                value_unit=value_unit,
                duplicate_policy=duplicate_policy,
                null_policy=null_policy,
            )
            for case in build_ghcn_metric_adversarial_cases(
                target_date=target_date,
                metric=metric,
                element=element,
                comparison=comparison,
                threshold_celsius=threshold_opt,
                value_unit=value_unit,
                accepted_qflags=qflags_set,
                station_ids=station_set,
                duplicate_policy=duplicate_policy,
                null_policy=null_policy,
            ):
                csb = execute_sql_sandboxed(
                    sql=validated.normalized_sql,
                    table_name=table_name,
                    columns=columns,
                    rows=case.rows,
                    timeout_seconds=min(timeout_seconds, 5),
                    memory_mb=memory_mb,
                    cancel_event=cancel_event,
                    runner_url=runner_url,
                    runner_secret=runner_secret,
                )
                if not csb.ok:
                    adversarial_results.append(
                        {
                            "case_name": case.name,
                            "origin_kind": case.origin_kind,
                            "passed": False,
                            "error_code": csb.error_code or "ADVERSARIAL_EXECUTION_ERROR",
                            "expected": case.expected_value,
                            "actual": None,
                        }
                    )
                    continue
                c_val = None
                if csb.rows:
                    row0 = csb.rows[0]
                    if result_col and result_col in row0:
                        c_val = row0[result_col]
                    elif len(row0) == 1 and not result_col:
                        c_val = next(iter(row0.values()), None)
                passed = _values_match(c_val, case.expected_value, tolerance)
                adversarial_results.append(
                    {
                        "case_name": case.name,
                        "origin_kind": case.origin_kind,
                        "passed": passed,
                        "expected": case.expected_value,
                        "actual": c_val,
                    }
                )
        elif oracle_kind == "generic_metric":
            metric_col = contract_spec.get("metric_col")
            agg = contract_spec.get("agg")
            if not metric_col or not agg:
                return SqlVerificationReport(
                    status="UNKNOWN",
                    reason_code="MISSING_GENERIC_ORACLE_FIELDS",
                    engine_version=ENGINE_VERSION,
                    normalized_sql=validated.normalized_sql,
                    sql_result_rows=sb.rows,
                    oracle_result={},
                    adversarial_results=[],
                )
            raw_t = contract_spec.get("threshold")
            oracle = evaluate_generic_metric(
                rows,
                metric_col=str(metric_col),
                agg=str(agg),
                filter_col=contract_spec.get("filter_col"),
                filter_value=contract_spec.get("filter_value"),
                threshold=float(raw_t) if raw_t is not None else None,
                null_policy=null_policy,
            )
    except ValidationError as exc:
        return SqlVerificationReport(
            status="REJECTED",
            reason_code=exc.reason_code,
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result={},
            adversarial_results=adversarial_results,
        )

    if oracle is None:
        return SqlVerificationReport(
            status="UNKNOWN",
            reason_code="NO_INDEPENDENT_ORACLE",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result={},
            adversarial_results=adversarial_results,
        )

    if len(sb.rows) != 1:
        return SqlVerificationReport(
            status="DISPROVED",
            reason_code="UNEXPECTED_ROW_CARDINALITY",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result=oracle.__dict__,
            adversarial_results=adversarial_results,
            witness={
                "witness_kind": "snapshot_row_mismatch",
                "failed_obligation": "row_cardinality",
                "assignment": {"row_count": len(sb.rows)},
                "expected_value": 1,
                "actual_value": len(sb.rows),
                "rechecked_independently": True,
            },
        )

    row0 = sb.rows[0]
    if result_col:
        if result_col not in row0:
            return SqlVerificationReport(
                status="UNKNOWN",
                reason_code="RESULT_COLUMN_NOT_FOUND",
                engine_version=ENGINE_VERSION,
                normalized_sql=validated.normalized_sql,
                sql_result_rows=sb.rows,
                oracle_result=oracle.__dict__,
                adversarial_results=adversarial_results,
            )
        sql_val = row0[result_col]
    elif len(row0) == 1:
        sql_val = next(iter(row0.values()))
    else:
        return SqlVerificationReport(
            status="UNKNOWN",
            reason_code="AMBIGUOUS_RESULT_COLUMN",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result=oracle.__dict__,
            adversarial_results=adversarial_results,
        )

    if not _values_match(sql_val, oracle.result_value, tolerance):
        return SqlVerificationReport(
            status="DISPROVED",
            reason_code="ORACLE_MISMATCH",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result=oracle.__dict__,
            adversarial_results=adversarial_results,
            witness={
                "witness_kind": "snapshot_row_mismatch",
                "failed_obligation": "independent_oracle_comparison",
                "assignment": {"result_column": result_col or next(iter(row0.keys()))},
                "expected_value": oracle.result_value,
                "actual_value": sql_val,
                "rechecked_independently": True,
            },
        )

    # Never mark valid SQL as DISPROVED if an adversarial subprocess crashed/timed out!
    infra_adv = [a for a in adversarial_results if a.get("error_code")]
    if infra_adv:
        return SqlVerificationReport(
            status="UNKNOWN",
            reason_code=str(infra_adv[0]["error_code"]),
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result=oracle.__dict__,
            adversarial_results=adversarial_results,
        )

    failed_adv = [a for a in adversarial_results if not a["passed"]]
    if failed_adv:
        first = failed_adv[0]
        return SqlVerificationReport(
            status="DISPROVED",
            reason_code="ADVERSARIAL_EDGE_CASE_FAILED",
            engine_version=ENGINE_VERSION,
            normalized_sql=validated.normalized_sql,
            sql_result_rows=sb.rows,
            oracle_result=oracle.__dict__,
            adversarial_results=adversarial_results,
            witness={
                "witness_kind": "boundary_case",
                "failed_obligation": first["case_name"],
                "assignment": {"origin_kind": "test_synthetic"},
                "expected_value": first["expected"],
                "actual_value": first["actual"],
                "rechecked_independently": True,
                "note": "Synthetic edge-case fixture (not an observed source row)",
            },
        )

    return SqlVerificationReport(
        status="TESTED_SNAPSHOT",
        reason_code="ORACLE_AND_ADVERSARIAL_MATCH",
        engine_version=ENGINE_VERSION,
        normalized_sql=validated.normalized_sql,
        sql_result_rows=sb.rows,
        oracle_result=oracle.__dict__,
        adversarial_results=adversarial_results,
    )
