"""Scoped adversarial synthetic edge-case checks for SQL contracts.

STRICTLY LABELED `origin_kind = test_synthetic` — NEVER stored as source observations.
Derives expected values directly from the independent reference oracle!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from axiara.verify.sql.oracle import evaluate_ghcn_fraction_exceeding


@dataclass(frozen=True)
class AdversarialCase:
    name: str
    origin_kind: str
    rows: list[dict[str, Any]]
    expected_value: float | int | None


def build_ghcn_adversarial_cases(
    target_date: str,
    threshold_celsius: float,
    *,
    value_unit: str = "tenths_c",
    accepted_qflags: set[str] | None = None,
) -> list[AdversarialCase]:
    scale = 10.0 if value_unit == "tenths_c" else 1.0
    thresh_raw = threshold_celsius * scale
    q_ok = {""} if accepted_qflags is None else accepted_qflags
    # Choose a quality flag guaranteed NOT to be in accepted_qflags (if possible)
    bad_qflag = next((q for q in ("X", "Z", "Q", "S") if q not in q_ok), None)
    raw_cases: list[tuple[str, list[dict[str, Any]]]] = [
        (
            "all_missing_empty_denominator",
            [{"station_id": "STN_A", "obs_date": target_date, "element": "TMAX", "value": None, "qflag": ""}],
        ),
        (
            "strict_boundary_equal_to_threshold",
            [
                {"station_id": "STN_A", "obs_date": target_date, "element": "TMAX", "value": thresh_raw, "qflag": ""},
                {"station_id": "STN_B", "obs_date": target_date, "element": "TMAX", "value": thresh_raw + 1.0, "qflag": ""},
            ],
        ),
        (
            "boundary_date_excluded",
            [
                {"station_id": "STN_A", "obs_date": "1999-12-31", "element": "TMAX", "value": thresh_raw + 100.0, "qflag": ""},
                {"station_id": "STN_B", "obs_date": target_date, "element": "TMAX", "value": thresh_raw + 10.0, "qflag": ""},
            ],
        ),
    ]
    if bad_qflag is not None:
        raw_cases.append(
            (
                "quality_flagged_row_excluded",
                [
                    {"station_id": "STN_A", "obs_date": target_date, "element": "TMAX", "value": thresh_raw + 50.0, "qflag": bad_qflag},
                    {"station_id": "STN_B", "obs_date": target_date, "element": "TMAX", "value": thresh_raw - 10.0, "qflag": ""},
                ],
            )
        )

    cases: list[AdversarialCase] = []
    for name, rows in raw_cases:
        expected = evaluate_ghcn_fraction_exceeding(
            rows,
            target_date=target_date,
            station_ids=None,
            threshold_celsius=threshold_celsius,
            accepted_qflags=q_ok,
            value_unit=value_unit,
        ).result_value
        cases.append(AdversarialCase(name=name, origin_kind="test_synthetic", rows=rows, expected_value=expected))
    return cases
