"""Isolated subprocess & remote checker-runner client for Axiara Verify Algebra checks.

Defenses:
- Spawns child in its own session (`start_new_session=True`) so timeout/cancel kills the
  entire process tree (`os.killpg(pid, SIGKILL)`).
- Runs in a disposable staging temp directory with stripped environment (no secrets/DB/B2 creds).
- Best-effort OS rlimits (`RLIMIT_CPU`, `RLIMIT_AS`, `RLIMIT_CORE=0`, `RLIMIT_FSIZE`).
  NOTE: Subprocess rlimits alone are NOT kernel/network isolation; production MUST deploy
  `sandbox_backend=remote_runner` inside a network-isolated, read-only container/microVM!
"""

from __future__ import annotations

import contextlib
import hmac
import json
import logging
import os
import signal
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import asdict
from pathlib import Path
from typing import Any

import httpx

from axiara.core.errors import ValidationError
from axiara.verify.algebra.checker import (
    ENGINE_VERSION,
    AlgebraCheckReport,
    ObligationResult,
    SolutionBranch,
)

logger = logging.getLogger("axiara.verify.algebra.worker")


def _kill_process_tree(proc: subprocess.Popen[str]) -> None:
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError):
        with contextlib.suppress(OSError):
            proc.kill()
    with contextlib.suppress(subprocess.TimeoutExpired, OSError, ValueError):
        proc.communicate(timeout=2)


_SUBPROCESS_SCRIPT = r"""
import json, resource, sys
payload = json.load(sys.stdin)
timeout_s = int(payload.get("timeout_seconds", 10))
mem_mb = int(payload.get("memory_mb", 512))
for lim, val in (
    (resource.RLIMIT_CPU, (timeout_s + 2, timeout_s + 2)),
    (resource.RLIMIT_AS, (mem_mb * 1024 * 1024, mem_mb * 1024 * 1024)),
    (resource.RLIMIT_CORE, (0, 0)),
    (resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024)),
):
    try:
        resource.setrlimit(lim, val)
    except (ValueError, OSError):
        pass

from axiara.core.errors import ValidationError
from axiara.verify.algebra.checker import SolutionBranch, verify_algebra_claim

try:
    branches = [SolutionBranch(**b) for b in payload["candidate_branches"]]
    report = verify_algebra_claim(
        variable=payload["variable"],
        parameters=payload["parameters"],
        predicate=payload["predicate"],
        domain_constraints=payload["domain_constraints"],
        candidate_branches=branches,
        timeout_seconds=timeout_s,
    )
    out = {
        "ok": True,
        "status": report.status,
        "reason_code": report.reason_code,
        "engine_version": report.engine_version,
        "variable": report.variable,
        "parameters": report.parameters,
        "denominators": report.denominators,
        "obligations": [o.__dict__ for o in report.obligations],
        "sympy_summary": report.sympy_summary,
        "canonical_encoding": report.canonical_encoding,
        "branch_overlaps": report.branch_overlaps,
    }
    sys.stdout.write(json.dumps(out))
except ValidationError as exc:
    sys.stdout.write(json.dumps({"ok": False, "error_kind": "validation", "reason_code": exc.reason_code, "message": exc.message}))
    sys.exit(2)
except Exception as exc:
    sys.stdout.write(json.dumps({"ok": False, "error_kind": "internal", "reason_code": type(exc).__name__.upper()}))
    sys.exit(3)
"""


def _unknown_report(
    *,
    variable: str,
    parameters: list[str],
    predicate: str,
    reason_code: str,
    duration_ms: int = 0,
) -> AlgebraCheckReport:
    return AlgebraCheckReport(
        status="UNKNOWN",
        reason_code=reason_code,
        engine_version=ENGINE_VERSION,
        variable=variable,
        parameters=list(parameters),
        denominators=[],
        obligations=[
            ObligationResult(
                obligation="all",
                status="UNKNOWN",
                reason_code=reason_code,
                duration_ms=duration_ms,
            )
        ],
        sympy_summary={"available": False},
        canonical_encoding={"variable": variable, "parameters": list(parameters), "predicate": predicate},
    )


def _run_algebra_remote(
    *,
    runner_url: str,
    runner_secret: str,
    payload: dict[str, Any],
    timeout_seconds: int,
) -> AlgebraCheckReport:
    target = runner_url.rstrip("/") + "/v1/check/algebra"
    try:
        with httpx.Client(timeout=timeout_seconds + 10.0, trust_env=False, follow_redirects=False) as client:
            resp = client.post(
                target,
                json=payload,
                headers={"X-Axiara-Runner-Secret": runner_secret},
            )
    except httpx.HTTPError:
        logger.warning("Remote algebra runner unreachable")
        return _unknown_report(
            variable=payload["variable"],
            parameters=payload["parameters"],
            predicate=payload["predicate"],
            reason_code="CHECKER_RUNNER_UNAVAILABLE",
        )
    if resp.status_code == 422:
        try:
            data = resp.json() if resp.headers.get("content-type", "").startswith("application/json") else {}
        except ValueError:
            data = {}
        if not isinstance(data, dict):
            data = {}
        raise ValidationError(
            str(data.get("reason_code", "ALGEBRA_REJECTED")),
            str(data.get("message", "Algebra input rejected by remote checker")),
        )
    if resp.status_code != 200:
        return _unknown_report(
            variable=payload["variable"],
            parameters=payload["parameters"],
            predicate=payload["predicate"],
            reason_code="CHECKER_RUNNER_ERROR",
        )
    try:
        data = resp.json()
    except ValueError:
        return _unknown_report(
            variable=payload["variable"],
            parameters=payload["parameters"],
            predicate=payload["predicate"],
            reason_code="CHECKER_RUNNER_INVALID_RESPONSE",
        )
    if not isinstance(data, dict) or not data.get("ok") or not hmac.compare_digest(
        str(data.get("variable", "")), str(payload["variable"])
    ):
        return _unknown_report(
            variable=payload["variable"],
            parameters=payload["parameters"],
            predicate=payload["predicate"],
            reason_code="CHECKER_RUNNER_INVALID_RESPONSE",
        )
    return AlgebraCheckReport(
        status=data["status"],
        reason_code=data["reason_code"],
        engine_version=data["engine_version"],
        variable=data["variable"],
        parameters=data["parameters"],
        denominators=data["denominators"],
        obligations=[ObligationResult(**o) for o in data["obligations"]],
        sympy_summary=data["sympy_summary"],
        canonical_encoding=data["canonical_encoding"],
        branch_overlaps=list(data.get("branch_overlaps", [])),
    )


def run_algebra_isolated(
    *,
    variable: str,
    parameters: list[str],
    predicate: str,
    domain_constraints: list[str],
    candidate_branches: list[SolutionBranch],
    timeout_seconds: int = 10,
    memory_mb: int = 512,
    cancel_event: threading.Event | None = None,
    runner_url: str | None = None,
    runner_secret: str | None = None,
) -> AlgebraCheckReport:
    """Execute algebra verification via remote isolated runner or bounded local subprocess."""
    if cancel_event is not None and cancel_event.is_set():
        return _unknown_report(
            variable=variable,
            parameters=parameters,
            predicate=predicate,
            reason_code="RUN_CANCELLED",
        )
    payload: dict[str, Any] = {
        "variable": variable,
        "parameters": parameters,
        "predicate": predicate,
        "domain_constraints": domain_constraints,
        "candidate_branches": [asdict(b) for b in candidate_branches],
        "timeout_seconds": timeout_seconds,
        "memory_mb": max(64, int(memory_mb)),
    }
    if runner_url:
        if not runner_secret:
            return _unknown_report(
                variable=variable,
                parameters=parameters,
                predicate=predicate,
                reason_code="CHECKER_RUNNER_MISCONFIGURED",
            )
        return _run_algebra_remote(
            runner_url=runner_url,
            runner_secret=runner_secret,
            payload=payload,
            timeout_seconds=timeout_seconds,
        )

    pkg_root = str(Path(__file__).resolve().parents[3])
    deadline = time.monotonic() + timeout_seconds + 5
    with tempfile.TemporaryDirectory(prefix="axiara_alg_") as stage_dir:
        safe_env = {
            "PATH": "/usr/bin:/bin",
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTHONPATH": pkg_root,
            "HOME": stage_dir,
            "TMPDIR": stage_dir,
        }
        proc = subprocess.Popen(  # noqa: S603
            [sys.executable, "-c", _SUBPROCESS_SCRIPT],
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            env=safe_env,
            cwd=stage_dir,
            close_fds=True,
            start_new_session=True,
        )
        pending_input: str | None = json.dumps(payload)
        stdout_text = ""
        while True:
            if cancel_event is not None and cancel_event.is_set():
                _kill_process_tree(proc)
                return _unknown_report(
                    variable=variable,
                    parameters=parameters,
                    predicate=predicate,
                    reason_code="RUN_CANCELLED",
                )
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                _kill_process_tree(proc)
                return _unknown_report(
                    variable=variable,
                    parameters=parameters,
                    predicate=predicate,
                    reason_code="SOLVER_TIMEOUT",
                    duration_ms=timeout_seconds * 1000,
                )
            try:
                stdout_text, _ = proc.communicate(
                    input=pending_input,
                    timeout=min(0.1, remaining) if cancel_event is not None else remaining,
                )
                break
            except subprocess.TimeoutExpired:
                pending_input = None
                continue

    try:
        data = json.loads(stdout_text) if stdout_text.strip() else {}
    except json.JSONDecodeError:
        logger.warning("Algebra worker returned non-JSON output (rc=%d)", proc.returncode)
        data = {}

    if proc.returncode != 0 or not data.get("ok"):
        if data.get("error_kind") == "validation":
            raise ValidationError(
                str(data.get("reason_code", "ALGEBRA_REJECTED")),
                str(data.get("message", "Algebra input rejected by restricted parser")),
            )
        logger.warning("Algebra worker failed rc=%d reason=%s", proc.returncode, data.get("reason_code"))
        return _unknown_report(
            variable=variable,
            parameters=parameters,
            predicate=predicate,
            reason_code="SOLVER_SUBPROCESS_ERROR",
        )

    return AlgebraCheckReport(
        status=data["status"],
        reason_code=data["reason_code"],
        engine_version=data["engine_version"],
        variable=data["variable"],
        parameters=data["parameters"],
        denominators=data["denominators"],
        obligations=[ObligationResult(**o) for o in data["obligations"]],
        sympy_summary=data["sympy_summary"],
        canonical_encoding=data["canonical_encoding"],
        branch_overlaps=list(data.get("branch_overlaps", [])),
    )
