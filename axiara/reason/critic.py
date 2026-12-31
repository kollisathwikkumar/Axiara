"""Deterministic obligation-coverage critic across Algebra and SQL adapters.

Inspects structured verification reports without ever letting a model override verdicts.
Flags missing/spurious/undefined branches, overlapping guards, uncovered obligations,
null/duplicate/date boundary risks, and witness references.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any

from axiara.verify.algebra.checker import AlgebraCheckReport
from axiara.verify.sql.checker import SqlVerificationReport


@dataclass(frozen=True)
class CriticFinding:
    code: str
    severity: str  # "blocking" | "warning" | "info"
    obligation: str
    message: str
    witness_ref: dict[str, Any] | None = None


@dataclass(frozen=True)
class CriticReport:
    adapter: str
    complete: bool
    failed_obligations: list[str]
    unchecked_obligations: list[str]
    risk_flags: list[str]
    findings: list[CriticFinding]

    def to_dict(self) -> dict[str, Any]:
        return {
            "adapter": self.adapter,
            "complete": self.complete,
            "failed_obligations": list(self.failed_obligations),
            "unchecked_obligations": list(self.unchecked_obligations),
            "risk_flags": list(self.risk_flags),
            "findings": [asdict(f) for f in self.findings],
        }


_REQUIRED_ALGEBRA_OBLIGATIONS = ("guard_coverage", "lost_solution", "spurious_solution")


def critique_algebra_report(report: AlgebraCheckReport) -> CriticReport:
    """Verify every required algebra obligation ran and was not left unchecked."""
    findings: list[CriticFinding] = []
    failed: list[str] = []
    unchecked: list[str] = []
    risk_flags: list[str] = []

    if report.denominators:
        risk_flags.append("denominator_definedness")
    if report.parameters:
        risk_flags.append("parameterized_guards")
    if report.branch_overlaps:
        risk_flags.append("overlapping_branch_guards")
        findings.append(
            CriticFinding(
                code="BRANCH_OVERLAP",
                severity="warning",
                obligation="branch_overlap",
                message=f"Branch guard pair(s) overlap: {', '.join(report.branch_overlaps)}",
            )
        )

    present = {o.obligation: o for o in report.obligations}
    for req in _REQUIRED_ALGEBRA_OBLIGATIONS:
        obl = present.get(req)
        if obl is None:
            unchecked.append(req)
            findings.append(
                CriticFinding(
                    code="OBLIGATION_MISSING",
                    severity="blocking",
                    obligation=req,
                    message=f"Required obligation '{req}' was not evaluated.",
                )
            )
        elif obl.status == "DISPROVED":
            failed.append(req)
            findings.append(
                CriticFinding(
                    code=f"FAILED_{req.upper()}",
                    severity="blocking",
                    obligation=req,
                    message=f"Obligation '{req}' failed with reason {obl.reason_code}.",
                    witness_ref=obl.witness,
                )
            )
        elif obl.status != "PROVED_SCOPED":
            unchecked.append(req)
            findings.append(
                CriticFinding(
                    code=obl.reason_code,
                    severity="warning",
                    obligation=req,
                    message=f"Obligation '{req}' remained {obl.status} ({obl.reason_code}).",
                )
            )

    for name, obl in present.items():
        if name in _REQUIRED_ALGEBRA_OBLIGATIONS:
            continue
        if obl.status == "DISPROVED":
            failed.append(name)
            findings.append(
                CriticFinding(
                    code=f"FAILED_{name.upper()}",
                    severity="blocking",
                    obligation=name,
                    message=f"Obligation '{name}' failed with reason {obl.reason_code}.",
                    witness_ref=obl.witness,
                )
            )
        elif obl.status != "PROVED_SCOPED":
            unchecked.append(name)

    complete = not failed and not unchecked
    return CriticReport(
        adapter="algebra",
        complete=complete,
        failed_obligations=sorted(set(failed)),
        unchecked_obligations=sorted(set(unchecked)),
        risk_flags=sorted(set(risk_flags)),
        findings=findings,
    )


def critique_sql_report(
    report: SqlVerificationReport,
    *,
    has_null_values: bool = False,
    has_duplicate_keys: bool = False,
    has_boundary_dates: bool = False,
) -> CriticReport:
    """Verify semantic oracle and boundary-fixture coverage for a SQL report."""
    findings: list[CriticFinding] = []
    failed: list[str] = []
    unchecked: list[str] = []
    risk_flags: list[str] = []

    if has_null_values:
        risk_flags.append("null_denominator_handling")
    if has_duplicate_keys:
        risk_flags.append("duplicate_key_resolution")
    if has_boundary_dates:
        risk_flags.append("date_boundary_filtering")
    risk_flags.append("finite_snapshot_only")

    if not report.oracle_result:
        unchecked.append("independent_oracle")
        findings.append(
            CriticFinding(
                code="ORACLE_MISSING",
                severity="blocking",
                obligation="independent_oracle",
                message="No independent oracle comparison was performed.",
            )
        )
    elif report.status == "DISPROVED" and report.reason_code in ("ORACLE_MISMATCH", "UNEXPECTED_ROW_CARDINALITY"):
        failed.append("independent_oracle")
        findings.append(
            CriticFinding(
                code=report.reason_code,
                severity="blocking",
                obligation="independent_oracle",
                message=f"SQL output mismatched independent oracle ({report.reason_code}).",
                witness_ref=report.witness,
            )
        )

    if not report.adversarial_results:
        unchecked.append("adversarial_boundary_fixtures")
        findings.append(
            CriticFinding(
                code="BOUNDARY_FIXTURES_MISSING",
                severity="warning",
                obligation="adversarial_boundary_fixtures",
                message="No synthetic boundary fixtures were run for this SQL contract.",
            )
        )
    else:
        for case in report.adversarial_results:
            cname = str(case.get("case_name", "unknown_case"))
            if case.get("error_code"):
                unchecked.append(cname)
                findings.append(
                    CriticFinding(
                        code=str(case["error_code"]),
                        severity="warning",
                        obligation=cname,
                        message=f"Boundary fixture '{cname}' did not complete cleanly.",
                    )
                )
            elif not case.get("passed"):
                failed.append(cname)
                findings.append(
                    CriticFinding(
                        code="BOUNDARY_CASE_FAILED",
                        severity="blocking",
                        obligation=cname,
                        message=f"Synthetic boundary fixture '{cname}' failed.",
                        witness_ref={
                            "expected": case.get("expected"),
                            "actual": case.get("actual"),
                            "origin_kind": case.get("origin_kind", "test_synthetic"),
                        },
                    )
                )

    complete = report.status == "TESTED_SNAPSHOT" and not failed and not unchecked
    return CriticReport(
        adapter="sql",
        complete=complete,
        failed_obligations=sorted(set(failed)),
        unchecked_obligations=sorted(set(unchecked)),
        risk_flags=sorted(set(risk_flags)),
        findings=findings,
    )
