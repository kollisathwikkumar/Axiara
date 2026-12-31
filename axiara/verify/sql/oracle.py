"""Independent pure-Python reference contract evaluator (NO DuckDB, NO SQLGlot).

Enforces explicit null_policy, duplicate_policy (including 'error'), finite-number checks,
unit conversion, accepted quality flags, coverage reporting, and empty-denominator -> None.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from axiara.core.errors import ValidationError


@dataclass(frozen=True)
class OracleResult:
    result_value: float | int | None
    numerator: int | float | None
    denominator: int
    total_input_rows: int
    excluded_missing: int
    excluded_quality_flag: int
    excluded_duplicate: int
    excluded_filter: int
    coverage_ratio: float | None
    undefined_reason: str | None = None


def evaluate_ghcn_fraction_exceeding(
    rows: list[dict[str, Any]],
    *,
    target_date: str,
    station_ids: set[str] | None,
    threshold_celsius: float = 30.0,
    accepted_qflags: set[str] | None = None,
    value_unit: str = "tenths_c",
    duplicate_policy: str = "exclude_conflict",
    null_policy: str = "exclude",
) -> OracleResult:
    """Reference evaluator for: fraction of stations with valid TMAX > threshold_celsius on target_date."""
    q_ok = {""} if accepted_qflags is None else {q.strip() for q in accepted_qflags}
    excluded_missing = 0
    excluded_qflag = 0
    excluded_filter = 0
    excluded_dup = 0

    candidates_by_station: dict[str, list[float]] = {}
    for row in rows:
        element = str(row.get("element", "")).upper()
        obs_date = str(row.get("obs_date", ""))
        station = str(row.get("station_id", ""))
        if element != "TMAX" or obs_date != target_date:
            excluded_filter += 1
            continue
        if station_ids is not None and station not in station_ids:
            excluded_filter += 1
            continue
        raw_val = row.get("value")
        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            if null_policy == "error":
                raise ValidationError("ORACLE_NULL_VALUE_REJECTED", "Null observation encountered under null_policy=error")
            excluded_missing += 1
            continue
        qflag = str(row.get("qflag") or "").strip()
        if qflag not in q_ok:
            excluded_qflag += 1
            continue
        try:
            num = float(raw_val)
        except (TypeError, ValueError) as exc:
            raise ValidationError("ORACLE_NON_NUMERIC_VALUE", "Non-numeric value encountered in snapshot") from exc
        if not math.isfinite(num):
            raise ValidationError("ORACLE_NON_FINITE_VALUE", "Non-finite value (NaN/Inf) encountered in snapshot")
        temp_c = num / 10.0 if value_unit == "tenths_c" else num
        candidates_by_station.setdefault(station, []).append(temp_c)

    resolved: dict[str, float] = {}
    for station, vals in sorted(candidates_by_station.items()):
        if len(vals) == 1:
            resolved[station] = vals[0]
        else:
            if duplicate_policy == "error":
                raise ValidationError("ORACLE_DUPLICATE_KEY", f"Duplicate observations found for station '{station}'")
            if duplicate_policy == "first":
                resolved[station] = vals[0]
                excluded_dup += len(vals) - 1
            elif duplicate_policy == "max":
                resolved[station] = max(vals)
                excluded_dup += len(vals) - 1
            elif duplicate_policy == "exclude_conflict":
                if len(set(vals)) == 1:
                    resolved[station] = vals[0]
                    excluded_dup += len(vals) - 1
                else:
                    excluded_dup += len(vals)
            else:
                raise ValidationError("ORACLE_UNSUPPORTED_DUP_POLICY", f"Unsupported duplicate_policy '{duplicate_policy}'")

    denominator = len(resolved)
    expected_total = len(station_ids) if station_ids is not None else len(candidates_by_station)
    coverage = (denominator / expected_total) if expected_total > 0 else None

    if denominator == 0:
        return OracleResult(
            result_value=None,
            numerator=0,
            denominator=0,
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
            undefined_reason="EMPTY_DENOMINATOR",
        )

    exceeding = sum(1 for v in resolved.values() if v > threshold_celsius)
    return OracleResult(
        result_value=exceeding / denominator,
        numerator=exceeding,
        denominator=denominator,
        total_input_rows=len(rows),
        excluded_missing=excluded_missing,
        excluded_quality_flag=excluded_qflag,
        excluded_duplicate=excluded_dup,
        excluded_filter=excluded_filter,
        coverage_ratio=coverage,
    )


def _compare_value(value: float, comparison: str, threshold: float) -> bool:
    if comparison == ">":
        return value > threshold
    if comparison == ">=":
        return value >= threshold
    if comparison == "<":
        return value < threshold
    if comparison == "<=":
        return value <= threshold
    if comparison == "=":
        return value == threshold
    if comparison == "!=":
        return value != threshold
    raise ValidationError("ORACLE_UNSUPPORTED_COMPARISON", f"Unsupported comparison '{comparison}'")


def evaluate_ghcn_metric(
    rows: list[dict[str, Any]],
    *,
    target_date: str,
    metric: str,
    element: str = "TMAX",
    comparison: str | None = None,
    threshold_celsius: float | None = None,
    station_ids: set[str] | None = None,
    accepted_qflags: set[str] | None = None,
    value_unit: str = "tenths_c",
    duplicate_policy: str = "exclude_conflict",
    null_policy: str = "exclude",
) -> OracleResult:
    """Reference evaluator for an explicit GHCN contract.

    Supports metric in {"fraction", "count", "avg", "sum", "min", "max"},
    any element (e.g. TMAX, TMIN), and explicit comparison + threshold_celsius.
    """
    if metric not in {"fraction", "count", "avg", "sum", "min", "max"}:
        raise ValidationError("ORACLE_UNSUPPORTED_METRIC", f"Unsupported GHCN metric '{metric}'")
    if metric == "fraction" and (comparison is None or threshold_celsius is None):
        raise ValidationError("ORACLE_MISSING_THRESHOLD", "fraction metric requires explicit comparison and threshold")
    if (comparison is None) != (threshold_celsius is None):
        raise ValidationError("ORACLE_INCOMPLETE_COMPARISON", "comparison and threshold must be provided together")
    if threshold_celsius is not None and not math.isfinite(threshold_celsius):
        raise ValidationError("ORACLE_NON_FINITE_THRESHOLD", "threshold_celsius must be finite")
    if value_unit not in {"tenths_c", "c"}:
        raise ValidationError("ORACLE_UNSUPPORTED_UNIT", f"Unsupported value_unit '{value_unit}'")

    target_elem = element.strip().upper()
    q_ok = {""} if accepted_qflags is None else {q.strip() for q in accepted_qflags}
    excluded_missing = 0
    excluded_qflag = 0
    excluded_filter = 0
    excluded_dup = 0

    candidates_by_station: dict[str, list[float]] = {}
    for row in rows:
        row_elem = str(row.get("element", "")).upper()
        obs_date = str(row.get("obs_date", ""))
        station = str(row.get("station_id", ""))
        if row_elem != target_elem or obs_date != target_date:
            excluded_filter += 1
            continue
        if station_ids is not None and station not in station_ids:
            excluded_filter += 1
            continue
        raw_val = row.get("value")
        if raw_val is None or (isinstance(raw_val, str) and raw_val.strip() == ""):
            if null_policy == "error":
                raise ValidationError("ORACLE_NULL_VALUE_REJECTED", "Null observation encountered under null_policy=error")
            excluded_missing += 1
            continue
        qflag = str(row.get("qflag") or "").strip()
        if qflag not in q_ok:
            excluded_qflag += 1
            continue
        try:
            num = float(raw_val)
        except (TypeError, ValueError) as exc:
            raise ValidationError("ORACLE_NON_NUMERIC_VALUE", "Non-numeric value encountered in snapshot") from exc
        if not math.isfinite(num):
            raise ValidationError("ORACLE_NON_FINITE_VALUE", "Non-finite value (NaN/Inf) encountered in snapshot")
        temp_c = num / 10.0 if value_unit == "tenths_c" else num
        candidates_by_station.setdefault(station, []).append(temp_c)

    resolved: dict[str, float] = {}
    for station, vals in sorted(candidates_by_station.items()):
        if len(vals) == 1:
            resolved[station] = vals[0]
        else:
            if duplicate_policy == "error":
                raise ValidationError("ORACLE_DUPLICATE_KEY", f"Duplicate observations found for station '{station}'")
            if duplicate_policy == "first":
                resolved[station] = vals[0]
                excluded_dup += len(vals) - 1
            elif duplicate_policy == "max":
                resolved[station] = max(vals)
                excluded_dup += len(vals) - 1
            elif duplicate_policy == "exclude_conflict":
                if len(set(vals)) == 1:
                    resolved[station] = vals[0]
                    excluded_dup += len(vals) - 1
                else:
                    excluded_dup += len(vals)
            else:
                raise ValidationError("ORACLE_UNSUPPORTED_DUP_POLICY", f"Unsupported duplicate_policy '{duplicate_policy}'")

    denominator = len(resolved)
    expected_total = len(station_ids) if station_ids is not None else len(candidates_by_station)
    coverage = (denominator / expected_total) if expected_total > 0 else None
    values = list(resolved.values())

    if metric == "count":
        if comparison is not None and threshold_celsius is not None:
            matched = sum(1 for v in values if _compare_value(v, comparison, threshold_celsius))
            return OracleResult(
                result_value=matched,
                numerator=matched,
                denominator=denominator,
                total_input_rows=len(rows),
                excluded_missing=excluded_missing,
                excluded_quality_flag=excluded_qflag,
                excluded_duplicate=excluded_dup,
                excluded_filter=excluded_filter,
                coverage_ratio=coverage,
            )
        return OracleResult(
            result_value=denominator,
            numerator=denominator,
            denominator=denominator,
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
        )

    if comparison is not None and threshold_celsius is not None and metric != "fraction":
        values = [v for v in values if _compare_value(v, comparison, threshold_celsius)]

    if metric == "fraction":
        if denominator == 0:
            return OracleResult(
                result_value=None,
                numerator=0,
                denominator=0,
                total_input_rows=len(rows),
                excluded_missing=excluded_missing,
                excluded_quality_flag=excluded_qflag,
                excluded_duplicate=excluded_dup,
                excluded_filter=excluded_filter,
                coverage_ratio=coverage,
                undefined_reason="EMPTY_DENOMINATOR",
            )
        assert comparison is not None and threshold_celsius is not None
        matched = sum(1 for v in values if _compare_value(v, comparison, threshold_celsius))
        return OracleResult(
            result_value=matched / denominator,
            numerator=matched,
            denominator=denominator,
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
        )

    if not values:
        return OracleResult(
            result_value=None,
            numerator=0,
            denominator=0,
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
            undefined_reason="EMPTY_DENOMINATOR",
        )

    if metric == "avg":
        total = sum(values)
        return OracleResult(
            result_value=total / len(values),
            numerator=total,
            denominator=len(values),
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
        )
    if metric == "sum":
        total = sum(values)
        return OracleResult(
            result_value=total,
            numerator=total,
            denominator=len(values),
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
        )
    if metric == "min":
        mv = min(values)
        return OracleResult(
            result_value=mv,
            numerator=mv,
            denominator=len(values),
            total_input_rows=len(rows),
            excluded_missing=excluded_missing,
            excluded_quality_flag=excluded_qflag,
            excluded_duplicate=excluded_dup,
            excluded_filter=excluded_filter,
            coverage_ratio=coverage,
        )
    mv = max(values)
    return OracleResult(
        result_value=mv,
        numerator=mv,
        denominator=len(values),
        total_input_rows=len(rows),
        excluded_missing=excluded_missing,
        excluded_quality_flag=excluded_qflag,
        excluded_duplicate=excluded_dup,
        excluded_filter=excluded_filter,
        coverage_ratio=coverage,
    )


def evaluate_generic_metric(
    rows: list[dict[str, Any]],
    *,
    metric_col: str,
    agg: str,
    filter_col: str | None = None,
    filter_value: Any = None,
    threshold: float | None = None,
    null_policy: str = "exclude",
) -> OracleResult:
    """Reference evaluator for count/sum/avg/ratio_gt contracts with explicit finite/null checks."""
    excluded_filter = 0
    excluded_missing = 0
    vals: list[float] = []

    for row in rows:
        if filter_col is not None and row.get(filter_col) != filter_value:
            excluded_filter += 1
            continue
        raw = row.get(metric_col)
        if raw is None or (isinstance(raw, str) and raw.strip() == ""):
            if null_policy == "error":
                raise ValidationError("ORACLE_NULL_VALUE_REJECTED", "Null metric value rejected under null_policy=error")
            excluded_missing += 1
            continue
        try:
            num = float(raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError("ORACLE_NON_NUMERIC_VALUE", "Non-numeric metric value encountered") from exc
        if not math.isfinite(num):
            raise ValidationError("ORACLE_NON_FINITE_VALUE", "Non-finite metric value (NaN/Inf) encountered")
        vals.append(num)

    denom = len(vals)
    total_considered = denom + excluded_missing
    coverage = (denom / total_considered) if total_considered > 0 else None

    if agg == "count":
        return OracleResult(denom, denom, denom, len(rows), excluded_missing, 0, 0, excluded_filter, coverage)
    if denom == 0:
        return OracleResult(
            None, 0, 0, len(rows), excluded_missing, 0, 0, excluded_filter, coverage, "EMPTY_DENOMINATOR"
        )
    if agg == "sum":
        s = sum(vals)
        return OracleResult(s, s, denom, len(rows), excluded_missing, 0, 0, excluded_filter, coverage)
    if agg == "avg":
        return OracleResult(sum(vals) / denom, sum(vals), denom, len(rows), excluded_missing, 0, 0, excluded_filter, coverage)
    if agg == "ratio_gt":
        if threshold is None:
            raise ValidationError("ORACLE_MISSING_THRESHOLD", "ratio_gt aggregation requires threshold")
        num_gt = sum(1 for v in vals if v > threshold)
        return OracleResult(num_gt / denom, num_gt, denom, len(rows), excluded_missing, 0, 0, excluded_filter, coverage)

    raise ValidationError("ORACLE_UNSUPPORTED_AGG", f"Unsupported aggregation '{agg}'")
