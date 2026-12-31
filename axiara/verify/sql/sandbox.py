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

import contextlib
import json
import logging
import os
import re
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass
from typing import Any

import httpx

logger = logging.getLogger("axiara.verify.sql.sandbox")

MAX_RESULT_ROWS = 1000
MAX_STDOUT_BYTES = 1_048_576  # 1 MiB
_ASCII_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]{0,63}$")


def _kill_process_tree(proc: subprocess.Popen[bytes]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(OSError):
            proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
        proc.communicate(timeout=2)


_SANDBOX_SCRIPT = r"""
import json, resource, sys
import duckdb

payload = json.load(sys.stdin)
timeout_s = int(payload.get("timeout_seconds", 10))
mem_mb = max(32, min(int(payload.get("memory_mb", 256)), 1024))
max_rows = int(payload.get("max_rows", 1000))

for lim, val in (
    (resource.RLIMIT_CPU, (timeout_s + 2, timeout_s + 2)),
    (resource.RLIMIT_CORE, (0, 0)),
    (resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024)),
):
    try:
        resource.setrlimit(lim, val)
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
    cancel_event: threading.Event | None = None,
    runner_url: str | None = None,
    runner_secret: str | None = None,
) -> SandboxResult:
    if cancel_event is not None and cancel_event.is_set():
        return SandboxResult(False, [], [], False, "duckdb-sandbox", "RUN_CANCELLED", is_infra_error=True)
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
    if runner_url:
        if not runner_secret:
            return SandboxResult(False, [], [], False, "duckdb-remote", "CHECKER_RUNNER_MISCONFIGURED", is_infra_error=True)
        try:
            with httpx.Client(timeout=timeout_seconds + 10.0, trust_env=False, follow_redirects=False) as client:
                resp = client.post(
                    runner_url.rstrip("/") + "/v1/check/sql",
                    json=payload,
                    headers={"X-Axiara-Runner-Secret": runner_secret},
                )
        except httpx.HTTPError:
            return SandboxResult(False, [], [], False, "duckdb-remote", "CHECKER_RUNNER_UNAVAILABLE", is_infra_error=True)
        if resp.status_code != 200:
            return SandboxResult(False, [], [], False, "duckdb-remote", "CHECKER_RUNNER_ERROR", is_infra_error=True)
        try:
            data = resp.json()
        except ValueError:
            return SandboxResult(False, [], [], False, "duckdb-remote", "CHECKER_RUNNER_INVALID_RESPONSE", is_infra_error=True)
        if not isinstance(data, dict):
            return SandboxResult(False, [], [], False, "duckdb-remote", "CHECKER_RUNNER_INVALID_RESPONSE", is_infra_error=True)
        return SandboxResult(
            ok=bool(data.get("ok")),
            columns=list(data.get("columns", [])),
            rows=list(data.get("rows", [])),
            truncated=bool(data.get("truncated", False)),
            engine_version=str(data.get("engine_version", "duckdb-remote")),
            error_code=data.get("error_code"),
            is_infra_error=bool(data.get("is_infra_error", False)),
        )

    deadline = time.monotonic() + timeout_seconds + 5
    with tempfile.TemporaryDirectory(prefix="axiara_sql_") as stage_dir:
        safe_env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "HOME": stage_dir,
            "TMPDIR": stage_dir,
        }
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _SANDBOX_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            env=safe_env,
            cwd=stage_dir,
            close_fds=True,
            start_new_session=True,
        )
        pending_input: bytes | None = json.dumps(payload).encode("utf-8")
        stdout_bytes = b""
        stderr_bytes = b""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                _kill_process_tree(proc)
                return SandboxResult(False, [], [], False, "duckdb-sandbox", "RUN_CANCELLED", is_infra_error=True)
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _kill_process_tree(proc)
                return SandboxResult(False, [], [], False, "duckdb-sandbox", "SQL_TIMEOUT", is_infra_error=True)
            try:
                stdout_bytes, stderr_bytes = proc.communicate(
                    input=pending_input,
                    timeout=min(0.1, remaining) if cancel_event is not None else remaining,
                )
                break
            except subprocess.TimeoutExpired:
                pending_input = None
                continue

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
