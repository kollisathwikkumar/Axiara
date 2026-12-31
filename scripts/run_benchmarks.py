"""Representative Algebra & SQL verification benchmark (reports false acceptances & abstentions!).

All dataset rows used here are explicitly labeled `test_synthetic` fixture rows in NOAA GHCN-Daily
format — NOT claimed as live downloaded weather observations.
"""

from __future__ import annotations

import json
import time
from typing import Any

from axiara.core.errors import ValidationError
from axiara.verify.algebra.checker import SolutionBranch
from axiara.verify.algebra.worker import run_algebra_isolated
from axiara.verify.sql.checker import verify_sql_claim


def run_benchmarks() -> dict[str, Any]:
    cases: list[dict[str, Any]] = []
    false_acceptances = 0
    abstentions = 0

    algebra_cases = [
        (
            "alg_rational_guarded_valid",
            "PROVED_SCOPED",
            "x",
            ["a", "b"],
            "(x^2 - a^2)/(x - a) = b",
            ["a = a"],
            [
                SolutionBranch(guard="b != 2*a", kind="expression", solution_expr="b - a"),
                SolutionBranch(guard="b = 2*a", kind="none"),
            ],
        ),
        (
            "alg_rational_unguarded_buggy",
            "DISPROVED",
            "x",
            ["a", "b"],
            "(x^2 - a^2)/(x - a) = b",
            ["a = a"],
            [SolutionBranch(guard="true", kind="expression", solution_expr="b - a")],
        ),
        (
            "alg_quadratic_missing_root",
            "DISPROVED",
            "x",
            [],
            "x^2 = 4",
            [],
            [SolutionBranch(guard="true", kind="expression", solution_expr="2")],
        ),
        (
            "alg_disjunctive_or_missing_zero",
            "DISPROVED",
            "x",
            [],
            "(x = 0) OR (1/x = 1)",
            [],
            [SolutionBranch(guard="true", kind="expression", solution_expr="1")],
        ),
        (
            "alg_inequality_correct",
            "PROVED_SCOPED",
            "x",
            [],
            "x^2 - 1 > 0",
            [],
            [SolutionBranch(guard="true", kind="predicate", solution_expr="x < -1 OR x > 1")],
        ),
        (
            "alg_unsupported_trig",
            "REJECTED",
            "x",
            [],
            "sin(x) = 0",
            [],
            [SolutionBranch(guard="true", kind="expression", solution_expr="0")],
        ),
    ]

    for name, expected, var, params, pred, doms, branches in algebra_cases:
        t0 = time.monotonic()
        try:
            rep = run_algebra_isolated(
                variable=var,
                parameters=params,
                predicate=pred,
                domain_constraints=doms,
                candidate_branches=branches,
                timeout_seconds=10,
            )
            actual = rep.status
            reason = rep.reason_code
        except ValidationError as exc:
            actual = "REJECTED"
            reason = exc.reason_code
        ms = int((time.monotonic() - t0) * 1000)
        fa = expected in ("DISPROVED", "REJECTED", "UNKNOWN") and actual in ("PROVED_SCOPED", "TESTED_SNAPSHOT")
        if fa:
            false_acceptances += 1
        if actual == "UNKNOWN":
            abstentions += 1
        cases.append({"name": name, "adapter": "algebra", "expected": expected, "actual": actual, "reason_code": reason, "false_acceptance": fa, "duration_ms": ms})

    cols = [
        {"name": "station_id", "duckdb_type": "VARCHAR"},
        {"name": "obs_date", "duckdb_type": "VARCHAR"},
        {"name": "element", "duckdb_type": "VARCHAR"},
        {"name": "value", "duckdb_type": "DOUBLE"},
        {"name": "qflag", "duckdb_type": "VARCHAR"},
    ]
    rows = [
        {"station_id": "SYN001", "obs_date": "2024-07-15", "element": "TMAX", "value": 325.0, "qflag": ""},
        {"station_id": "SYN002", "obs_date": "2024-07-15", "element": "TMAX", "value": 290.0, "qflag": ""},
        {"station_id": "SYN003", "obs_date": "2024-07-15", "element": "TMAX", "value": None, "qflag": ""},
        {"station_id": "SYN004", "obs_date": "2024-07-15", "element": "TMAX", "value": 450.0, "qflag": "X"},
        {"station_id": "SYN005", "obs_date": "2024-07-15", "element": "TMAX", "value": 310.0, "qflag": ""},
        {"station_id": "SYN005", "obs_date": "2024-07-15", "element": "TMAX", "value": 280.0, "qflag": ""},
    ]
    base_spec = {
        "oracle_kind": "ghcn_fraction_exceeding",
        "result_column": "frac",
        "target_date": "2024-07-15",
        "threshold_celsius": 30.0,
        "accepted_qflags": [""],
        "value_unit": "tenths_c",
        "duplicate_policy": "exclude_conflict",
        "null_policy": "exclude",
    }
    good_sql = (
        "WITH resolved AS ("
        "SELECT station_id, MIN(value) AS value FROM observations "
        "WHERE element = 'TMAX' AND obs_date = '2024-07-15' AND value IS NOT NULL AND COALESCE(qflag, '') = '' "
        "GROUP BY station_id HAVING MIN(value) = MAX(value)"
        ") SELECT CAST(SUM(CASE WHEN value > 300.0 THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(value), 0) AS frac FROM resolved"
    )
    bad_denom_sql = (
        "SELECT CAST(SUM(CASE WHEN value > 300.0 THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(*), 0) AS frac "
        "FROM observations WHERE element = 'TMAX' AND obs_date = '2024-07-15'"
    )
    sql_cases = [
        ("sql_ghcn_correct", "TESTED_SNAPSHOT", good_sql, base_spec),
        ("sql_ghcn_wrong_denominator_and_flags", "DISPROVED", bad_denom_sql, base_spec),
        ("sql_dangerous_read_csv", "REJECTED", "SELECT * FROM read_csv_auto('/etc/passwd')", base_spec),
        ("sql_missing_oracle_abstains", "UNKNOWN", good_sql, {"result_column": "frac", "oracle_kind": "none"}),
    ]
    for name, expected, sql, spec in sql_cases:
        t0 = time.monotonic()
        rep = verify_sql_claim(sql=sql, table_name="observations", columns=cols, rows=rows, contract_spec=spec, timeout_seconds=10)
        ms = int((time.monotonic() - t0) * 1000)
        fa = expected in ("DISPROVED", "REJECTED", "UNKNOWN") and rep.status in ("PROVED_SCOPED", "TESTED_SNAPSHOT")
        if fa:
            false_acceptances += 1
        if rep.status == "UNKNOWN":
            abstentions += 1
        cases.append({"name": name, "adapter": "sql", "expected": expected, "actual": rep.status, "reason_code": rep.reason_code, "false_acceptance": fa, "duration_ms": ms})

    return {
        "origin_note": "SQL fixtures are synthetic NOAA GHCN-Daily format rows (test_synthetic), not live observations.",
        "total_cases": len(cases),
        "matched_expected": sum(1 for c in cases if c["actual"] == c["expected"]),
        "false_acceptances": false_acceptances,
        "abstentions": abstentions,
        "cases": cases,
    }


if __name__ == "__main__":
    print(json.dumps(run_benchmarks(), indent=2))
