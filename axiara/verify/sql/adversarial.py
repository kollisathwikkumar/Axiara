"""Scoped adversarial synthetic edge-case checks for SQL contracts.

STRICTLY LABELED `origin_kind = test_synthetic` — NEVER stored as source observations.
Derives expected values directly from the independent reference oracle!
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from axiara.verify.sql.oracle import evaluate_ghcn_fraction_exceeding, evaluate_ghcn_metric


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
    station_ids: set[str] | None = None,
    duplicate_policy: str = "exclude_conflict",
    null_policy: str = "exclude",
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

    # Use permitted station identifiers, while retaining an excluded station for filter tests.
    allowed = sorted(station_ids) if station_ids is not None else ["STN_A", "STN_B"]
    excluded = "__AXIARA_EXCLUDED__"
    while station_ids is not None and excluded in station_ids:
        excluded += "_"
    first = allowed[0] if allowed else excluded
    second = allowed[1] if len(allowed) > 1 else excluded
    for case_name, rows in raw_cases:
        for index, row in enumerate(rows):
            row["station_id"] = first if row["station_id"] == "STN_A" else second
            if row["qflag"] == "" and q_ok:
                row["qflag"] = sorted(q_ok)[0]
            if case_name == "boundary_date_excluded" and index == 0 and target_date == "1999-12-31":
                row["obs_date"] = "1999-12-30"
    if station_ids is not None and allowed:
        raw_cases.append(("station_filter", [
            {"station_id": first, "obs_date": target_date, "element": "TMAX", "value": thresh_raw - 1, "qflag": next(iter(q_ok), "")},
            {"station_id": excluded, "obs_date": target_date, "element": "TMAX", "value": thresh_raw + 1, "qflag": next(iter(q_ok), "")},
        ]))
    cases: list[AdversarialCase] = []
    for name, rows in raw_cases:
        # A reject-on-null or reject-on-duplicate contract cannot assign a numeric
        # expected value to such fixtures; do not mislabel it as a query failure.
        if null_policy == "error" and any(r["value"] is None for r in rows):
            continue
        if duplicate_policy == "error" and len({r["station_id"] for r in rows if r["obs_date"] == target_date}) < sum(r["obs_date"] == target_date for r in rows):
            continue
        expected = evaluate_ghcn_fraction_exceeding(
            rows,
            target_date=target_date,
            station_ids=station_ids,
            threshold_celsius=threshold_celsius,
            accepted_qflags=q_ok,
            value_unit=value_unit,
            duplicate_policy=duplicate_policy,
            null_policy=null_policy,
        ).result_value
        cases.append(AdversarialCase(name=name, origin_kind="test_synthetic", rows=rows, expected_value=expected))
    return cases


def build_ghcn_metric_adversarial_cases(
    *,
    target_date: str,
    metric: str,
    element: str = "TMAX",
    comparison: str | None = None,
    threshold_celsius: float | None = None,
    value_unit: str = "tenths_c",
    accepted_qflags: set[str] | None = None,
    station_ids: set[str] | None = None,
    duplicate_policy: str = "exclude_conflict",
    null_policy: str = "exclude",
) -> list[AdversarialCase]:
    """Build synthetic edge-case fixtures for an explicit GHCN contract."""
    scale = 10.0 if value_unit == "tenths_c" else 1.0
    base_c = threshold_celsius if threshold_celsius is not None else 25.0
    thresh_raw = base_c * scale
    q_ok = {""} if accepted_qflags is None else accepted_qflags
    q_val = sorted(q_ok)[0] if q_ok else ""
    bad_qflag = next((q for q in ("X", "Z", "Q", "S") if q not in q_ok), None)
    other_date = "1999-12-30" if target_date == "1999-12-31" else "1999-12-31"
    other_elem = "TMIN" if element.upper() != "TMIN" else "TMAX"

    allowed = sorted(station_ids) if station_ids is not None else ["STN_A", "STN_B"]
    excluded = "__AXIARA_EXCLUDED__"
    while station_ids is not None and excluded in station_ids:
        excluded += "_"
    first = allowed[0] if allowed else excluded
    second = allowed[1] if len(allowed) > 1 else excluded

    raw_cases: list[tuple[str, list[dict[str, Any]]]] = [
        (
            "all_missing_empty_denominator",
            [{"station_id": first, "obs_date": target_date, "element": element, "value": None, "qflag": q_val}],
        ),
        (
            "strict_boundary_equal_to_threshold",
            [
                {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw, "qflag": q_val},
                {"station_id": second, "obs_date": target_date, "element": element, "value": thresh_raw + scale, "qflag": q_val},
            ],
        ),
        (
            "below_and_above_threshold",
            [
                {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw - scale, "qflag": q_val},
                {"station_id": second, "obs_date": target_date, "element": element, "value": thresh_raw + scale, "qflag": q_val},
            ],
        ),
        (
            "boundary_date_and_element_excluded",
            [
                {"station_id": first, "obs_date": other_date, "element": element, "value": thresh_raw + 10.0 * scale, "qflag": q_val},
                {"station_id": first, "obs_date": target_date, "element": other_elem, "value": thresh_raw - 10.0 * scale, "qflag": q_val},
                {"station_id": second, "obs_date": target_date, "element": element, "value": thresh_raw + 2.0 * scale, "qflag": q_val},
            ],
        ),
    ]
    if bad_qflag is not None:
        raw_cases.append(
            (
                "quality_flagged_row_excluded",
                [
                    {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw + 5.0 * scale, "qflag": bad_qflag},
                    {"station_id": second, "obs_date": target_date, "element": element, "value": thresh_raw - 2.0 * scale, "qflag": q_val},
                ],
            )
        )
    if duplicate_policy == "exclude_conflict":
        raw_cases.append(
            (
                "conflicting_duplicate_station_excluded",
                [
                    {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw + 5.0 * scale, "qflag": q_val},
                    {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw - 5.0 * scale, "qflag": q_val},
                    {"station_id": second, "obs_date": target_date, "element": element, "value": thresh_raw + 1.0 * scale, "qflag": q_val},
                ],
            )
        )
    if station_ids is not None and allowed:
        raw_cases.append(
            (
                "station_filter",
                [
                    {"station_id": first, "obs_date": target_date, "element": element, "value": thresh_raw - scale, "qflag": q_val},
                    {"station_id": excluded, "obs_date": target_date, "element": element, "value": thresh_raw + scale, "qflag": q_val},
                ],
            )
        )

    cases: list[AdversarialCase] = []
    for name, rows in raw_cases:
        if null_policy == "error" and any(r["value"] is None for r in rows):
            continue
        if duplicate_policy == "error" and len({r["station_id"] for r in rows if r["obs_date"] == target_date and r["element"] == element}) < sum(1 for r in rows if r["obs_date"] == target_date and r["element"] == element):
            continue
        expected = evaluate_ghcn_metric(
            rows,
            target_date=target_date,
            metric=metric,
            element=element,
            comparison=comparison,
            threshold_celsius=threshold_celsius,
            station_ids=station_ids,
            accepted_qflags=q_ok,
            value_unit=value_unit,
            duplicate_policy=duplicate_policy,
            null_policy=null_policy,
        ).result_value
        cases.append(AdversarialCase(name=name, origin_kind="test_synthetic", rows=rows, expected_value=expected))
    return cases
