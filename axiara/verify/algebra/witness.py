"""Independent pure-Python exact rational witness re-evaluator.

Completely independent of Z3 and SymPy! Re-evaluates candidate counterexamples
directly on the restricted AST using `fractions.Fraction` with explicit
undefined (division-by-zero) propagation.
"""

from __future__ import annotations

from dataclasses import dataclass
from fractions import Fraction
from typing import Any

from axiara.verify.algebra.parser import (
    BinaryExpr,
    BoolBinaryFormula,
    BoolConstFormula,
    CompareFormula,
    Expr,
    Formula,
    NotFormula,
    NumberExpr,
    UnaryExpr,
    VarExpr,
)


@dataclass(frozen=True)
class EvalResult:
    defined: bool
    value: Fraction | None = None


@dataclass(frozen=True)
class BoolEvalResult:
    defined: bool
    value: bool | None = None


def parse_assignment_fraction(raw: Any) -> Fraction | None:
    """Parse a rational/integer assignment value strictly without floats."""
    if isinstance(raw, Fraction):
        return raw
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return Fraction(raw)
    if isinstance(raw, str):
        text = raw.strip()
        try:
            if "/" in text:
                num, den = text.split("/", 1)
                return Fraction(int(num.strip()), int(den.strip()))
            return Fraction(text)
        except Exception:
            return None
    return None


def eval_expr_exact(expr: Expr, env: dict[str, Fraction]) -> EvalResult:
    if isinstance(expr, NumberExpr):
        return EvalResult(defined=True, value=expr.value)
    if isinstance(expr, VarExpr):
        if expr.name not in env:
            return EvalResult(defined=False)
        return EvalResult(defined=True, value=env[expr.name])
    if isinstance(expr, UnaryExpr):
        inner = eval_expr_exact(expr.operand, env)
        if not inner.defined or inner.value is None:
            return EvalResult(defined=False)
        return EvalResult(defined=True, value=-inner.value if expr.op == "-" else inner.value)
    if isinstance(expr, BinaryExpr):
        left = eval_expr_exact(expr.left, env)
        right = eval_expr_exact(expr.right, env)
        if not left.defined or not right.defined or left.value is None or right.value is None:
            return EvalResult(defined=False)
        if expr.op == "+":
            return EvalResult(defined=True, value=left.value + right.value)
        if expr.op == "-":
            return EvalResult(defined=True, value=left.value - right.value)
        if expr.op == "*":
            return EvalResult(defined=True, value=left.value * right.value)
        if expr.op == "/":
            if right.value == 0:
                return EvalResult(defined=False)
            return EvalResult(defined=True, value=left.value / right.value)
        if expr.op == "^":
            if right.value.denominator != 1:
                return EvalResult(defined=False)
            exp = int(right.value)
            if exp < 0 and left.value == 0:
                return EvalResult(defined=False)
            if exp == 0 and left.value == 0:
                return EvalResult(defined=False)
            # Guard against rational bit-length blowup
            bit_est = max(left.value.numerator.bit_length(), left.value.denominator.bit_length()) * abs(exp)
            if bit_est > 2048:
                return EvalResult(defined=False)
            return EvalResult(defined=True, value=left.value**exp)
    return EvalResult(defined=False)


def eval_formula_exact(formula: Formula, env: dict[str, Fraction]) -> BoolEvalResult:
    if isinstance(formula, BoolConstFormula):
        return BoolEvalResult(defined=True, value=formula.value)
    if isinstance(formula, CompareFormula):
        left = eval_expr_exact(formula.left, env)
        right = eval_expr_exact(formula.right, env)
        if not left.defined or not right.defined or left.value is None or right.value is None:
            return BoolEvalResult(defined=False)
        lv, rv = left.value, right.value
        res = {
            "=": lv == rv,
            "!=": lv != rv,
            "<": lv < rv,
            "<=": lv <= rv,
            ">": lv > rv,
            ">=": lv >= rv,
        }[formula.op]
        return BoolEvalResult(defined=True, value=res)
    if isinstance(formula, NotFormula):
        inner = eval_formula_exact(formula.operand, env)
        if not inner.defined or inner.value is None:
            return BoolEvalResult(defined=False)
        return BoolEvalResult(defined=True, value=not inner.value)
    if isinstance(formula, BoolBinaryFormula):
        b_left = eval_formula_exact(formula.left, env)
        b_right = eval_formula_exact(formula.right, env)
        if formula.op == "AND":
            if b_left.defined and b_left.value is False:
                return BoolEvalResult(defined=True, value=False)
            if b_right.defined and b_right.value is False:
                return BoolEvalResult(defined=True, value=False)
            if b_left.defined and b_right.defined:
                return BoolEvalResult(defined=True, value=bool(b_left.value and b_right.value))
            return BoolEvalResult(defined=False)
        if formula.op == "OR":
            if b_left.defined and b_left.value is True:
                return BoolEvalResult(defined=True, value=True)
            if b_right.defined and b_right.value is True:
                return BoolEvalResult(defined=True, value=True)
            if b_left.defined and b_right.defined:
                return BoolEvalResult(defined=True, value=bool(b_left.value or b_right.value))
            return BoolEvalResult(defined=False)
    return BoolEvalResult(defined=False)
