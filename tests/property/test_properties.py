"""Property-based tests using Hypothesis."""

from __future__ import annotations

from fractions import Fraction

from hypothesis import given, settings
from hypothesis import strategies as st

from axiara.core.canonical import sha256_canonical
from axiara.trace.reports import escape_csv_cell
from axiara.verify.algebra.checker import SolutionBranch, verify_algebra_claim
from axiara.verify.algebra.parser import parse_expression
from axiara.verify.algebra.witness import eval_expr_exact


@given(
    st.dictionaries(
        keys=st.text(alphabet="abcde", min_size=1, max_size=5),
        values=st.integers(min_value=-1000, max_value=1000),
        max_size=6,
    )
)
def test_canonical_hash_order_invariant(d: dict[str, int]) -> None:
    fwd = dict(sorted(d.items()))
    rev = dict(sorted(d.items(), reverse=True))
    assert sha256_canonical(fwd) == sha256_canonical(rev)


@given(st.text(min_size=1, max_size=40))
def test_csv_escape_neutralizes_formula_prefixes(text: str) -> None:
    escaped = escape_csv_cell(text)
    stripped = text.lstrip(" \t\r\n\v\f\u00a0")
    dangerous = ("=", "+", "-", "@", "|", "\t", "\r", "\n")
    if text[0] in dangerous or (stripped and stripped[0] in dangerous):
        assert escaped.startswith("'")
    else:
        assert escaped == text


@given(
    a=st.integers(min_value=-20, max_value=20).filter(lambda v: v != 0),
    b=st.integers(min_value=-20, max_value=20),
)
@settings(max_examples=25, deadline=None)
def test_linear_equation_solution_exact_match(a: int, b: int) -> None:
    """Property: for a*x + b = 0 (a != 0), exact AST eval at x = -b/a equals 0."""
    expr = parse_expression("a*x + b")
    sol = Fraction(-b, a)
    res = eval_expr_exact(expr, {"a": Fraction(a), "b": Fraction(b), "x": sol})
    assert res.defined is True
    assert res.value == Fraction(0)


@given(
    c=st.integers(min_value=-10, max_value=10),
    d=st.integers(min_value=-10, max_value=10).filter(lambda v: v != 0),
)
@settings(max_examples=15, deadline=None)
def test_z3_proves_affine_solution_property(c: int, d: int) -> None:
    report = verify_algebra_claim(
        variable="x",
        parameters=[],
        predicate=f"{d}*x + {c} = 0",
        domain_constraints=[],
        candidate_branches=[
            SolutionBranch(guard="true", kind="expression", solution_expr=f"({-c})/({d})"),
        ],
        timeout_seconds=5,
    )
    assert report.status == "PROVED_SCOPED"
