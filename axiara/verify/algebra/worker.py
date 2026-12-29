"""Isolated subprocess worker for Axiara Verify Algebra checks.

Runs solver execution in a fresh child process with:
- strict wall-clock timeout & kill on overrun
- stripped environment (no secrets/API keys/DB creds inherited!)
- CPU & memory resource limits (best-effort per OS kernel)
- structured JSON error channel preserving exact reason codes
"""

from __future__ import annotations

import json
import logging
import subprocess
import sys
from dataclasses import asdict
from pathlib import Path
from typing import Any

from axiara.core.errors import ValidationError
from axiara.verify.algebra.checker import (
    ENGINE_VERSION,
    AlgebraCheckReport,
    ObligationResult,
    SolutionBranch,
)

logger = logging.getLogger("axiara.verify.algebra.worker")

_SUBPROCESS_SCRIPT = r"""
import json, resource, sys
payload = json.load(sys.stdin)
timeout_s = int(payload.get("timeout_seconds", 10))
mem_mb = int(payload.get("memory_mb", 512))
try:
    resource.setrlimit(resource.RLIMIT_CPU, (timeout_s + 2, timeout_s + 2))
except (ValueError, OSError):
    pass
try:
    limit = mem_mb * 1024 * 1024
    resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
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
    }
    sys.stdout.write(json.dumps(out))
except ValidationError as exc:
    sys.stdout.write(json.dumps({"ok": False, "error_kind": "validation", "reason_code": exc.reason_code, "message": exc.message}))
    sys.exit(2)
except Exception as exc:
    sys.stdout.write(json.dumps({"ok": False, "error_kind": "internal", "reason_code": type(exc).__name__.upper()}))
    sys.exit(3)
"""


def run_algebra_isolated(
    *,
    variable: str,
    parameters: list[str],
    predicate: str,
    domain_constraints: list[str],
    candidate_branches: list[SolutionBranch],
    timeout_seconds: int = 10,
    memory_mb: int = 512,
) -> AlgebraCheckReport:
    """Execute algebra verification inside a resource-bounded child process."""
    payload: dict[str, Any] = {
        "variable": variable,
        "parameters": parameters,
        "predicate": predicate,
        "domain_constraints": domain_constraints,
        "candidate_branches": [asdict(b) for b in candidate_branches],
        "timeout_seconds": timeout_seconds,
        "memory_mb": max(64, int(memory_mb)),
    }
    pkg_root = str(Path(__file__).resolve().parents[3])
    safe_env = {
        "PATH": "/usr/bin:/bin",
        "PYTHONDONTWRITEBYTECODE": "1",
        "PYTHONPATH": pkg_root,
    }
    try:
        proc = subprocess.run(  # noqa: S603
            [sys.executable, "-c", _SUBPROCESS_SCRIPT],
            input=json.dumps(payload),
            capture_output=True,
            text=True,
            timeout=timeout_seconds + 5,
            env=safe_env,
            check=False,
        )
    except subprocess.TimeoutExpired:
        return AlgebraCheckReport(
            status="UNKNOWN",
            reason_code="SOLVER_TIMEOUT",
            engine_version=ENGINE_VERSION,
            variable=variable,
            parameters=list(parameters),
            denominators=[],
            obligations=[
                ObligationResult(
                    obligation="all",
                    status="UNKNOWN",
                    reason_code="SOLVER_TIMEOUT",
                    duration_ms=timeout_seconds * 1000,
                )
            ],
            sympy_summary={"available": False},
            canonical_encoding={"variable": variable, "parameters": list(parameters), "predicate": predicate},
        )

    try:
        data = json.loads(proc.stdout) if proc.stdout.strip() else {}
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
        return AlgebraCheckReport(
            status="UNKNOWN",
            reason_code="SOLVER_SUBPROCESS_ERROR",
            engine_version=ENGINE_VERSION,
            variable=variable,
            parameters=list(parameters),
            denominators=[],
            obligations=[
                ObligationResult(
                    obligation="all",
                    status="UNKNOWN",
                    reason_code="SOLVER_SUBPROCESS_ERROR",
                    duration_ms=0,
                )
            ],
            sympy_summary={"available": False},
            canonical_encoding={"variable": variable, "parameters": list(parameters), "predicate": predicate},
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
    )
