"""Data quality validation for quarantined datasets (never silently fills or imputes!)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any


@dataclass(frozen=True)
class QualityReport:
    row_count: int
    missing_counts: dict[str, int]
    duplicate_key_count: int
    anomaly_count: int
    anomalies: list[str]
    schema_hash: str
    passed_strict_checks: bool
    has_conflicts: bool


def validate_dataset_quality(
    rows: list[dict[str, Any]],
    *,
    required_fields: list[str],
    numeric_ranges: dict[str, tuple[float, float]] | None = None,
    unique_keys: list[str] | None = None,
    qflag_field: str | None = None,
    accepted_qflags: set[str] | None = None,
    schema_hash: str,
) -> QualityReport:
    anomalies: list[str] = []
    missing_counts: dict[str, int] = dict.fromkeys(required_fields, 0)
    ranges = numeric_ranges or {}

    for idx, row in enumerate(rows):
        for field in required_fields:
            val = row.get(field)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                missing_counts[field] += 1
        for field, (lo, hi) in ranges.items():
            val = row.get(field)
            if val is None or (isinstance(val, str) and val.strip() == ""):
                continue
            try:
                num = float(val)
            except (TypeError, ValueError):
                anomalies.append(f"row_{idx}:{field}:non_numeric")
                continue
            if not math.isfinite(num):
                anomalies.append(f"row_{idx}:{field}:non_finite")
                continue
            if num < lo or num > hi:
                anomalies.append(f"row_{idx}:{field}:out_of_range")
        if qflag_field and accepted_qflags is not None:
            qf = str(row.get(qflag_field) or "").strip()
            if qf not in accepted_qflags:
                anomalies.append(f"row_{idx}:{qflag_field}:flagged_{qf}")

    dup_count = 0
    has_conflicts = False
    if unique_keys:
        seen: dict[tuple[Any, ...], dict[str, Any]] = {}
        for row in rows:
            key = tuple(row.get(k) for k in unique_keys)
            if key in seen:
                dup_count += 1
                if seen[key] != row:
                    has_conflicts = True
            else:
                seen[key] = row

    missing_total = sum(missing_counts.values())
    passed = len(anomalies) == 0 and not has_conflicts and missing_total == 0 and dup_count == 0
    return QualityReport(
        row_count=len(rows),
        missing_counts=missing_counts,
        duplicate_key_count=dup_count,
        anomaly_count=len(anomalies),
        anomalies=anomalies[:50],  # cap stored sample
        schema_hash=schema_hash,
        passed_strict_checks=passed,
        has_conflicts=has_conflicts,
    )
