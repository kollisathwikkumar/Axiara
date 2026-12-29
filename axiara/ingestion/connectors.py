"""Approved read-only connector registry (including NOAA GHCN-Daily parser)."""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Any

from axiara.core.errors import ValidationError


@dataclass(frozen=True)
class ConnectorSpec:
    connector_id: str
    description: str
    default_columns: list[dict[str, str]]
    unique_keys: list[str]
    required_fields: list[str]
    numeric_ranges: dict[str, tuple[float, float]]


APPROVED_CONNECTORS: dict[str, ConnectorSpec] = {
    "noaa_ghcn_daily": ConnectorSpec(
        connector_id="noaa_ghcn_daily",
        description="NOAA Global Historical Climatology Network Daily (GHCN-Daily) station observations",
        default_columns=[
            {"name": "station_id", "duckdb_type": "VARCHAR"},
            {"name": "obs_date", "duckdb_type": "VARCHAR"},
            {"name": "element", "duckdb_type": "VARCHAR"},
            {"name": "value", "duckdb_type": "DOUBLE"},
            {"name": "qflag", "duckdb_type": "VARCHAR"},
        ],
        unique_keys=["station_id", "obs_date", "element"],
        required_fields=["station_id", "obs_date", "element"],
        # GHCN-Daily TMAX/TMIN are tenths of degrees Celsius (-900 to +650 covers extreme Earth bounds)
        numeric_ranges={"value": (-900.0, 10000.0)},
    ),
    "tabular_csv": ConnectorSpec(
        connector_id="tabular_csv",
        description="Generic approved UTF-8 CSV snapshot connector (strict schema required)",
        default_columns=[],
        unique_keys=[],
        required_fields=[],
        numeric_ranges={},
    ),
    "tabular_json": ConnectorSpec(
        connector_id="tabular_json",
        description="Generic approved UTF-8 JSON records snapshot connector (strict schema required)",
        default_columns=[],
        unique_keys=[],
        required_fields=[],
        numeric_ranges={},
    ),
}


def normalize_ghcn_rows(raw_rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Normalize raw GHCN-Daily CSV rows WITHOUT inventing or imputing missing values."""
    normalized: list[dict[str, Any]] = []
    for row in raw_rows:
        station = str(row.get("station_id") or row.get("STATION") or "").strip()
        obs_date = str(row.get("obs_date") or row.get("DATE") or "").strip()
        element = str(row.get("element") or row.get("ELEMENT") or "").strip().upper()
        if not station or not obs_date or not element:
            raise ValidationError("GHCN_MISSING_KEY", "GHCN row missing station_id, obs_date, or element")
        raw_val = row.get("value") if "value" in row else row.get("DATA_VALUE")
        parsed_val: float | None
        if raw_val is None or str(raw_val).strip() == "":
            parsed_val = None
        else:
            try:
                parsed_val = float(raw_val)
            except (TypeError, ValueError) as exc:
                raise ValidationError("GHCN_NON_NUMERIC_VALUE", "GHCN value must be numeric or empty") from exc
            if not math.isfinite(parsed_val):
                raise ValidationError("GHCN_NON_FINITE_VALUE", "GHCN value must be finite")
        raw_q = row.get("qflag") if "qflag" in row else row.get("Q_FLAG")
        qflag = "" if raw_q is None else str(raw_q).strip()
        normalized.append(
            {
                "station_id": station,
                "obs_date": obs_date,
                "element": element,
                "value": parsed_val,
                "qflag": qflag,
            }
        )
    return normalized
