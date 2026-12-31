"""Quarantine parsing with strict size limits, compression-ratio cap, encoding & shape checks."""

from __future__ import annotations

import csv
import gzip
import io
import json
import zlib
from dataclasses import dataclass
from typing import Any

from axiara.core.errors import ValidationError

MAX_DECOMPRESSED_BYTES = 52_428_800  # 50 MiB
MAX_COMPRESSION_RATIO = 50
MAX_ROWS = 200_000


@dataclass(frozen=True)
class QuarantineParsed:
    rows: list[dict[str, Any]]
    columns: list[str]
    format_kind: str


def safe_decompress_gzip(
    raw_bytes: bytes,
    max_bytes: int = MAX_DECOMPRESSED_BYTES,
    max_ratio: int = MAX_COMPRESSION_RATIO,
) -> bytes:
    """Decompress gzip with streaming output cap and compression-ratio cap (zip-bomb defense)."""
    if not raw_bytes:
        raise ValidationError("EMPTY_GZIP", "Gzip payload is empty")
    max_allowed = min(max_bytes, max(len(raw_bytes) * max_ratio, 65536))
    chunks: list[bytes] = []
    total = 0
    try:
        with gzip.GzipFile(fileobj=io.BytesIO(raw_bytes), mode="rb") as gz:
            while True:
                chunk = gz.read(65536)
                if not chunk:
                    break
                total += len(chunk)
                if total > max_allowed:
                    raise ValidationError(
                        "DECOMPRESSION_BOMB_REJECTED",
                        "Decompressed payload exceeded size or compression-ratio limit",
                    )
                chunks.append(chunk)
    except ValidationError:
        raise
    except (gzip.BadGzipFile, EOFError, zlib.error, OSError) as exc:
        raise ValidationError("INVALID_GZIP", "Corrupted or invalid gzip stream") from exc
    return b"".join(chunks)


def parse_csv_strict(raw_bytes: bytes, max_bytes: int = MAX_DECOMPRESSED_BYTES) -> QuarantineParsed:
    if len(raw_bytes) > max_bytes:
        raise ValidationError("PAYLOAD_TOO_LARGE", "CSV payload exceeds maximum byte limit")
    try:
        text = raw_bytes.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ValidationError("INVALID_ENCODING", "CSV payload must be valid UTF-8") from exc

    try:
        raw_reader = csv.reader(io.StringIO(text), strict=True)
        header = next(raw_reader, None)
        if not header:
            raise ValidationError("CSV_EMPTY_HEADER", "CSV payload is missing header row")
        columns = [c.strip() for c in header]
        if any(not c for c in columns) or len(set(columns)) != len(columns):
            raise ValidationError("CSV_INVALID_HEADER", "CSV headers must be non-empty and unique")

        expected_len = len(columns)
        rows: list[dict[str, Any]] = []
        for idx, values in enumerate(raw_reader, start=1):
            if idx > MAX_ROWS:
                raise ValidationError("ROW_LIMIT_EXCEEDED", f"Dataset exceeds {MAX_ROWS} rows")
            if len(values) != expected_len:
                raise ValidationError(
                    "CSV_MALFORMED_ROW",
                    f"Row {idx} has {len(values)} columns (expected {expected_len})",
                )
            rows.append({columns[i]: values[i].strip() for i in range(expected_len)})
    except ValidationError:
        raise
    except csv.Error as exc:
        raise ValidationError("CSV_PARSE_ERROR", "Malformed CSV syntax") from exc
    return QuarantineParsed(rows=rows, columns=columns, format_kind="csv")


def _reject_non_finite_json(token: str) -> Any:
    raise ValidationError("JSON_NON_FINITE", f"Non-standard JSON numeric token '{token}' rejected")


def parse_json_records_strict(raw_bytes: bytes, max_bytes: int = MAX_DECOMPRESSED_BYTES) -> QuarantineParsed:
    if len(raw_bytes) > max_bytes:
        raise ValidationError("PAYLOAD_TOO_LARGE", "JSON payload exceeds maximum byte limit")
    try:
        parsed = json.loads(raw_bytes.decode("utf-8"), parse_constant=_reject_non_finite_json)
    except ValidationError:
        raise
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise ValidationError("INVALID_JSON", "Payload is not valid UTF-8 JSON") from exc
    if not isinstance(parsed, list) or not all(isinstance(r, dict) for r in parsed):
        raise ValidationError("JSON_INVALID_SHAPE", "JSON dataset must be an array of objects")
    if len(parsed) > MAX_ROWS:
        raise ValidationError("ROW_LIMIT_EXCEEDED", f"Dataset exceeds {MAX_ROWS} rows")
    columns: list[str] = []
    seen: set[str] = set()
    for row in parsed:
        for k in row:
            if k not in seen:
                seen.add(k)
                columns.append(str(k))
    return QuarantineParsed(rows=parsed, columns=columns, format_kind="json")
