"""Unit tests for Axiara Verify SQL engine, GHCN-Daily oracle, and ingestion pipeline."""

from __future__ import annotations

import gzip

import pytest

from axiara.core.errors import ValidationError
from axiara.ingestion.quarantine import parse_csv_strict, safe_decompress_gzip
from axiara.verify.sql.checker import verify_sql_claim
from axiara.verify.sql.oracle import evaluate_ghcn_fraction_exceeding
from axiara.verify.sql.parser import validate_readonly_sql

GHCN_COLUMNS = [
    {"name": "station_id", "duckdb_type": "VARCHAR"},
    {"name": "obs_date", "duckdb_type": "VARCHAR"},
    {"name": "element", "duckdb_type": "VARCHAR"},
    {"name": "value", "duckdb_type": "DOUBLE"},
    {"name": "qflag", "duckdb_type": "VARCHAR"},
]

GHCN_ROWS = [
    {"station_id": "S1", "obs_date": "2024-07-01", "element": "TMAX", "value": 320.0, "qflag": ""},  # 32.0 C > 30
    {"station_id": "S2", "obs_date": "2024-07-01", "element": "TMAX", "value": 300.0, "qflag": ""},  # 30.0 C == 30 (not >)
    {"station_id": "S3", "obs_date": "2024-07-01", "element": "TMAX", "value": 285.0, "qflag": ""},  # 28.5 C
    {"station_id": "S4", "obs_date": "2024-07-01", "element": "TMAX", "value": None, "qflag": ""},   # missing excluded
    {"station_id": "S5", "obs_date": "2024-07-01", "element": "TMAX", "value": 450.0, "qflag": "X"}, # flagged excluded
    {"station_id": "S6", "obs_date": "2024-06-30", "element": "TMAX", "value": 400.0, "qflag": ""},  # wrong date
]

VALID_GHCN_SQL = """
SELECT
    CAST(SUM(CASE WHEN value > 300 THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(value), 0) AS frac
FROM observations
WHERE element = 'TMAX'
  AND obs_date = '2024-07-01'
  AND value IS NOT NULL
  AND COALESCE(qflag, '') = ''
"""

BUGGY_GHCN_SQL_MISSING_QFLAG = """
SELECT
    CAST(SUM(CASE WHEN value > 300 THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(value), 0) AS frac
FROM observations
WHERE element = 'TMAX'
  AND obs_date = '2024-07-01'
  AND value IS NOT NULL
"""


def test_ghcn_oracle_exact_semantics() -> None:
    res = evaluate_ghcn_fraction_exceeding(
        GHCN_ROWS,
        target_date="2024-07-01",
        station_ids=None,
        threshold_celsius=30.0,
        accepted_qflags={""},
    )
    assert res.denominator == 3
    assert res.numerator == 1
    assert res.excluded_missing == 1
    assert res.excluded_quality_flag == 1
    assert res.excluded_filter == 1
    assert abs((res.result_value or 0.0) - (1.0 / 3.0)) < 1e-9


def test_ghcn_oracle_empty_denominator_returns_undefined() -> None:
    res = evaluate_ghcn_fraction_exceeding(
        [{"station_id": "S1", "obs_date": "2024-07-01", "element": "TMAX", "value": None, "qflag": ""}],
        target_date="2024-07-01",
        station_ids=None,
    )
    assert res.result_value is None
    assert res.undefined_reason == "EMPTY_DENOMINATOR"


def test_ghcn_oracle_excludes_conflicting_duplicates() -> None:
    rows = [
        {"station_id": "S1", "obs_date": "2024-07-01", "element": "TMAX", "value": 310.0, "qflag": ""},
        {"station_id": "S1", "obs_date": "2024-07-01", "element": "TMAX", "value": 250.0, "qflag": ""},
        {"station_id": "S2", "obs_date": "2024-07-01", "element": "TMAX", "value": 320.0, "qflag": ""},
    ]
    res = evaluate_ghcn_fraction_exceeding(rows, target_date="2024-07-01", station_ids=None, duplicate_policy="exclude_conflict")
    assert res.denominator == 1
    assert res.excluded_duplicate == 2
    assert res.result_value == 1.0


def test_sql_verify_valid_ghcn_returns_tested_snapshot() -> None:
    report = verify_sql_claim(
        sql=VALID_GHCN_SQL,
        table_name="observations",
        columns=GHCN_COLUMNS,
        rows=GHCN_ROWS,
        contract_spec={
            "oracle_kind": "ghcn_fraction_exceeding",
            "target_date": "2024-07-01",
            "threshold_celsius": 30.0,
            "accepted_qflags": [""],
            "result_column": "frac",
        },
    )
    # Finite snapshot checks MUST be TESTED_SNAPSHOT, never PROVED_SCOPED!
    assert report.status == "TESTED_SNAPSHOT"
    assert all(a["passed"] for a in report.adversarial_results)


def test_sql_verify_buggy_query_disproved_with_witness() -> None:
    report = verify_sql_claim(
        sql=BUGGY_GHCN_SQL_MISSING_QFLAG,
        table_name="observations",
        columns=GHCN_COLUMNS,
        rows=GHCN_ROWS,
        contract_spec={
            "oracle_kind": "ghcn_fraction_exceeding",
            "target_date": "2024-07-01",
            "threshold_celsius": 30.0,
            "accepted_qflags": [""],
            "result_column": "frac",
        },
    )
    assert report.status == "DISPROVED"
    assert report.reason_code == "ORACLE_MISMATCH"
    assert report.witness is not None
    assert report.witness["rechecked_independently"] is True


def test_sql_verify_without_oracle_returns_unknown() -> None:
    report = verify_sql_claim(
        sql="SELECT COUNT(value) AS n FROM observations",
        table_name="observations",
        columns=GHCN_COLUMNS,
        rows=GHCN_ROWS,
        contract_spec={"oracle_kind": "none"},
    )
    assert report.status == "UNKNOWN"
    assert report.reason_code == "NO_INDEPENDENT_ORACLE"


def test_sql_parser_allows_valid_cte() -> None:
    sql = """
    WITH clean AS (
        SELECT station_id, value FROM observations WHERE element = 'TMAX'
    )
    SELECT COUNT(value) AS cnt FROM clean
    """
    validated = validate_readonly_sql(
        sql,
        allowed_tables={"observations"},
        allowed_columns={"observations": {"station_id", "obs_date", "element", "value", "qflag"}},
    )
    assert validated.referenced_tables == ("observations",)
    assert validated.cte_names == ("clean",)


def test_gzip_decompression_bomb_blocked() -> None:
    bomb = gzip.compress(b"A" * 200_000)
    with pytest.raises(ValidationError) as exc:
        safe_decompress_gzip(bomb, max_bytes=10_000)
    assert exc.value.reason_code == "DECOMPRESSION_BOMB_REJECTED"


def test_csv_strict_rejects_duplicate_headers() -> None:
    with pytest.raises(ValidationError) as exc:
        parse_csv_strict(b"a,a\n1,2\n")
    assert exc.value.reason_code == "CSV_INVALID_HEADER"


def test_adversarial_fixtures_respect_station_filter() -> None:
    from axiara.verify.sql.adversarial import build_ghcn_adversarial_cases
    cases = build_ghcn_adversarial_cases('2024-07-15', 30, station_ids={'STN_A'})
    by_name = {c.name: c for c in cases}
    assert by_name['strict_boundary_equal_to_threshold'].expected_value == 0.0
    assert by_name['station_filter'].expected_value == 0.0


def test_filtered_ghcn_query_not_disproved_by_unfiltered_fixtures() -> None:
    from axiara.verify.sql.checker import verify_sql_claim
    columns = [{'name': n, 'duckdb_type': t} for n, t in [('station_id','VARCHAR'),('obs_date','VARCHAR'),('element','VARCHAR'),('value','DOUBLE'),('qflag','VARCHAR')]]
    rows = [{'station_id':'STN_A','obs_date':'2024-07-15','element':'TMAX','value':300,'qflag':''}]
    sql = "SELECT CAST(SUM(CASE WHEN value > 300 THEN 1 ELSE 0 END) AS DOUBLE)/NULLIF(COUNT(value),0) AS frac FROM observations WHERE station_id='STN_A' AND element='TMAX' AND obs_date='2024-07-15' AND value IS NOT NULL AND COALESCE(qflag,'')=''"
    report = verify_sql_claim(sql=sql, table_name='observations', columns=columns, rows=rows, contract_spec={'oracle_kind':'ghcn_fraction_exceeding','result_column':'frac','target_date':'2024-07-15','threshold_celsius':30,'station_ids':['STN_A']})
    assert report.status == 'TESTED_SNAPSHOT'


def test_validator_strict_checks_fail_on_missing_and_duplicates() -> None:
    from axiara.ingestion.validator import validate_dataset_quality

    # Clean dataset passes strict checks
    clean = validate_dataset_quality(
        [{"station_id": "S1", "obs_date": "2024-07-15", "value": 300.0}],
        required_fields=["station_id", "obs_date", "value"],
        numeric_ranges={"value": (-1000.0, 1000.0)},
        unique_keys=["station_id", "obs_date"],
        schema_hash="h",
    )
    assert clean.passed_strict_checks is True

    # Missing required field MUST fail strict checks
    missing = validate_dataset_quality(
        [{"station_id": "S1", "obs_date": "2024-07-15", "value": "   "}],
        required_fields=["station_id", "obs_date", "value"],
        numeric_ranges={"value": (-1000.0, 1000.0)},
        unique_keys=["station_id", "obs_date"],
        schema_hash="h",
    )
    assert missing.missing_counts["value"] == 1
    assert missing.passed_strict_checks is False

    # Identical duplicate key MUST fail strict checks (even without conflict)
    ident_dup = validate_dataset_quality(
        [
            {"station_id": "S1", "obs_date": "2024-07-15", "value": 300.0},
            {"station_id": "S1", "obs_date": "2024-07-15", "value": 300.0},
        ],
        required_fields=["station_id", "obs_date", "value"],
        unique_keys=["station_id", "obs_date"],
        schema_hash="h",
    )
    assert ident_dup.duplicate_key_count == 1
    assert ident_dup.has_conflicts is False
    assert ident_dup.passed_strict_checks is False

    # Conflicting duplicate key MUST fail strict checks
    conflict_dup = validate_dataset_quality(
        [
            {"station_id": "S1", "obs_date": "2024-07-15", "value": 300.0},
            {"station_id": "S1", "obs_date": "2024-07-15", "value": 250.0},
        ],
        required_fields=["station_id", "obs_date", "value"],
        unique_keys=["station_id", "obs_date"],
        schema_hash="h",
    )
    assert conflict_dup.duplicate_key_count == 1
    assert conflict_dup.has_conflicts is True
    assert conflict_dup.passed_strict_checks is False
