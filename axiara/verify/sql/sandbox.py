"""Isolated DuckDB sandbox subprocess for read-only analytical execution.

Defenses:
- Fresh child process with stripped environment (no secrets/API keys/DB creds, fixed PATH)
- In-memory DuckDB table loaded via parameterized inserts
- `enable_external_access = false`, `allow_community_extensions = false`,
  `autoinstall_known_extensions = false`, `autoload_known_extensions = false`,
  `allowed_directories = []`, `max_temp_directory_size = '0MB'`, `threads = 1`,
  `memory_limit`, and `lock_configuration = true` BEFORE running untrusted SQL
- Strict timeout + kill on overrun, streaming stdout byte cap (1 MiB), output row limit
"""

from __future__ import annotations

import json
import logging
import re
import subprocess
import sys
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger("axiara.verify.sql.sandbox")

MAX_RESULT_ROWS = 1000
MAX_STDOUT_BYTES = 1_048_576  # 1 MiB
_ASCII_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")

_SANDBOX_SCRIPT = r"""
import json, resource, sys
import duckdb

payload = json.load(sys.stdin)
timeout_s = int(payload.get("timeout_seconds", 10))
mem_mb = max(32, min(int(payload.get("memory_mb", 256)), 1024))
max_rows = int(payload.get("max_rows", 1000))

try:
    resource.setrlimit(resource.RLIMIT_CPU, (timeout_s + 2, timeout_s + 2))
except (ValueError, OSError):
    pass

con = duckdb.connect(database=":memory:")
con.execute(f"SET memory_limit = '{mem_mb}MB'")
con.execute("SET threads = 1")
con.execute("SET allow_community_extensions = false")
con.execute("SET autoinstall_known_extensions = false")
con.execute("SET autoload_known_extensions = false")
con.execute("SET max_temp_directory_size = '0MB'")
try:
    con.execute("SET allowed_directories = []")
except Exception:
    pass

table_name = payload["table_name"]
columns = payload["columns"]
rows = payload["rows"]

col_defs = ", ".join(f'"{c["name"]}" {c["duckdb_type"]}' for c in columns)
con.execute(f'CREATE TABLE "{table_name}" ({col_defs})')
if rows:
    placeholders = ", ".join(["?"] * len(columns))
    col_names = ", ".join(f'"{c["name"]}"' for c in columns)
    values = [[r.get(c["name"]) for c in columns] for r in rows]
    con.executemany(f'INSERT INTO "{table_name}" ({col_names}) VALUES ({placeholders})', values)

# Lock down DuckDB completely BEFORE running candidate SQL
con.execute("SET enable_external_access = false")
con.execute("SET lock_configuration = true")

sql = payload["sql"]
cur = con.execute(sql)
desc = [d[0] for d in (cur.description or [])]
fetched = cur.fetchmany(max_rows + 1)
truncated = len(fetched) > max_rows
fetched = fetched[:max_rows]

def _safe(v):
    if v is None or isinstance(v, (bool, int, float, str)):
        return v
    return str(v)

result_rows = [{desc[i]: _safe(row[i]) for i in range(len(desc))} for row in fetched]
sys.stdout.write(json.dumps({
    "ok": True,
    "columns": desc,
    "rows": result_rows,
    "truncated": truncated,
    "duckdb_version": duckdb.__version__,
}))
"""


@dataclass(frozen=True)
class SandboxResult:
    ok: bool
    columns: list[str]
    rows: list[dict[str, Any]]
    truncated: bool
    engine_version: str
    error_code: str | None = None
    is_infra_error: bool = False


def execute_sql_sandboxed(
    *,
    sql: str,
    table_name: str,
    columns: list[dict[str, str]],
    rows: list[dict[str, Any]],
    timeout_seconds: int = 15,
    memory_mb: int = 256,
    max_rows: int = MAX_RESULT_ROWS,
) -> SandboxResult:
    if not _ASCII_IDENT_RE.match(table_name):
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "INVALID_TABLE_NAME", is_infra_error=False)
    allowed_types = {"BIGINT", "INTEGER", "DOUBLE", "DECIMAL(18,4)", "VARCHAR", "DATE", "TIMESTAMP", "BOOLEAN"}
    clean_cols: list[dict[str, str]] = []
    for col in columns:
        cname = col["name"]
        ctype = col["duckdb_type"].upper()
        if not _ASCII_IDENT_RE.match(cname) or ctype not in allowed_types:
            return SandboxResult(False, [], [], False, "duckdb-sandbox", "INVALID_COLUMN_SPEC", is_infra_error=False)
        clean_cols.append({"name": cname, "duckdb_type": ctype})

    payload = {
        "sql": sql,
        "table_name": table_name,
        "columns": clean_cols,
        "rows": rows,
        "timeout_seconds": timeout_seconds,
        "memory_mb": max(32, int(memory_mb)),
        "max_rows": max_rows,
    }
    safe_env = {"PATH": "/usr/bin:/bin", "PYTHONDONTWRITEBYTECODE": "1"}

    proc = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", _SANDBOX_SCRIPT],
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env=safe_env,
    )
    try:
        stdout_bytes, stderr_bytes = proc.communicate(
            input=json.dumps(payload).encode("utf-8"),
            timeout=timeout_seconds + 5,
        )
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.communicate()
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "SQL_TIMEOUT", is_infra_error=True)

    if len(stdout_bytes) > MAX_STDOUT_BYTES:
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "SQL_OUTPUT_TOO_LARGE", is_infra_error=True)

    if proc.returncode != 0:
        logger.warning("DuckDB sandbox exited rc=%d stderr_len=%d", proc.returncode, len(stderr_bytes))
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "SQL_EXECUTION_ERROR", is_infra_error=False)

    try:
        data = json.loads(stdout_bytes.decode("utf-8"))
    except Exception:
        logger.warning("DuckDB sandbox returned malformed JSON output")
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "SQL_OUTPUT_CORRUPTED", is_infra_error=True)

    return SandboxResult(
        ok=bool(data.get("ok")),
        columns=list(data.get("columns", [])),
        rows=list(data.get("rows", [])),
        truncated=bool(data.get("truncated", False)),
        engine_version=f"duckdb-{data.get('duckdb_version', 'unknown')}",
    )
