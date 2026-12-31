"""Unit tests for Axiara Verify Algebra engine (AST, Z3, SymPy, exact Fraction witness)."""

from __future__ import annotations

from axiara.verify.algebra.checker import SolutionBranch, verify_algebra_claim
from axiara.verify.algebra.parser import collect_denominators_formula, format_expr, parse_formula
from axiara.verify.algebra.worker import run_algebra_isolated


def test_design_spec_example_unguarded_solution_disproved() -> None:
    """(x^2 - a^2)/(x - a) = b with unguarded x = b - a MUST be DISPROVED (spurious root at x = a)."""
    report = verify_algebra_claim(
        variable="x",
        parameters=["a", "b"],
        predicate="(x^2 - a^2) / (x - a) = b",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="true", kind="expression", solution_expr="b - a"),
        ],
    )
    assert report.status == "DISPROVED"
    assert report.reason_code == "FAILED_SPURIOUS_SOLUTION"
    spurious = next(o for o in report.obligations if o.obligation == "spurious_solution")
    assert spurious.status == "DISPROVED"
    assert spurious.witness is not None
    assert spurious.witness["rechecked_independently"] is True
    assert spurious.witness["recheck_reason"] == "domain_violation_confirmed"
    assert "(x - a)" in report.denominators


def test_design_spec_example_repaired_guarded_solution_proved() -> None:
    """(x^2 - a^2)/(x - a) = b with properly guarded branches MUST be PROVED_SCOPED."""
    report = verify_algebra_claim(
        variable="x",
        parameters=["a", "b"],
        predicate="(x^2 - a^2) / (x - a) = b",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="b != 2*a", kind="expression", solution_expr="b - a"),
            SolutionBranch(guard="b = 2*a", kind="none"),
        ],
    )
    assert report.status == "PROVED_SCOPED"
    assert report.reason_code == "ALL_OBLIGATIONS_UNSAT"
    assert all(o.status == "PROVED_SCOPED" for o in report.obligations)


def test_missing_branch_detected_as_uncovered_guard() -> None:
    report = verify_algebra_claim(
        variable="x",
        parameters=["a", "b"],
        predicate="(x^2 - a^2) / (x - a) = b",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="b != 2*a", kind="expression", solution_expr="b - a"),
        ],
    )
    assert report.status == "DISPROVED"
    cov = next(o for o in report.obligations if o.obligation == "guard_coverage")
    assert cov.status == "DISPROVED"
    assert cov.witness is not None
    assert cov.witness["rechecked_independently"] is True


def test_lost_solution_detected() -> None:
    """x^2 = 4 with only x = 2 loses x = -2."""
    report = verify_algebra_claim(
        variable="x",
        parameters=[],
        predicate="x^2 = 4",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="true", kind="expression", solution_expr="2"),
        ],
    )
    assert report.status == "DISPROVED"
    assert report.reason_code == "FAILED_LOST_SOLUTION"


def test_quadratic_both_roots_proved_via_predicate_branch() -> None:
    report = verify_algebra_claim(
        variable="x",
        parameters=[],
        predicate="x^2 - 4 = 0",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="true", kind="predicate", solution_expr="x = 2 OR x = -2"),
        ],
    )
    assert report.status == "PROVED_SCOPED"


def test_linear_inequality_proved() -> None:
    report = verify_algebra_claim(
        variable="x",
        parameters=["a"],
        predicate="a*x > 1",
        domain_constraints=["a > 0"],
        candidate_branches=[
            SolutionBranch(guard="a > 0", kind="predicate", solution_expr="x > 1/a"),
        ],
    )
    assert report.status == "PROVED_SCOPED"


def test_denominator_extracted_before_cancellation() -> None:
    ast = parse_formula("(x^2 - 1)/(x - 1) = 2")
    denoms = [format_expr(d) for d in collect_denominators_formula(ast)]
    assert denoms == ["(x - 1)"]


def test_isolated_subprocess_worker() -> None:
    report = run_algebra_isolated(
        variable="x",
        parameters=["a", "b"],
        predicate="(x^2 - a^2) / (x - a) = b",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="b != 2*a", kind="expression", solution_expr="b - a"),
            SolutionBranch(guard="b = 2*a", kind="none"),
        ],
        timeout_seconds=10,
    )
    assert report.status == "PROVED_SCOPED"


def test_variable_domain_scopes_both_candidate_and_original() -> None:
    report = verify_algebra_claim(variable='x', parameters=[], predicate='x^2 = 4', domain_constraints=['x > 0'], candidate_branches=[SolutionBranch(guard='true',kind='expression',solution_expr='2')])
    assert report.status == 'PROVED_SCOPED'


def test_contradictory_domain_rejected() -> None:
    import pytest

    from axiara.core.errors import ValidationError
    with pytest.raises(ValidationError):
        verify_algebra_claim(variable='x', parameters=[], predicate='x=1', domain_constraints=['x>0','x<0'], candidate_branches=[SolutionBranch(guard='true',kind='expression',solution_expr='2')])
