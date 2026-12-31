"""Axiara Verify Algebra Checker using Z3 + SymPy with independent exact witness checks.

Checks all formal obligations for guarded candidate solutions over reals:
1. guard_coverage:       D(p) AND NOT(OR_i guard_i(p))
2. branch_expr_defined:  D(p) AND guard_i(p) AND NOT Def(solution_expr_i(p))
3. lost_solution:        D(p) AND P_true(p,x) AND NOT S_true(p,x)
4. spurious_solution:    D(p) AND S_true(p,x) AND NOT P_true(p,x)
(Plus informational branch_overlap detection.)

Soundness guarantees:
- Denominators & 0^0 definedness are tracked LOCALLY per atomic comparison (Kleene 3-valued logic),
  matching `witness.py` exactly — preventing disjunctive `OR` branches from silently dropping roots!
- Division by zero is treated explicitly via definedness guards.
- Every counterexample witness from Z3 is independently re-evaluated on the original AST
  with exact Fraction arithmetic (`witness.py`) before marking DISPROVED.
- Timeouts / Z3 `unknown` results return UNKNOWN — never PROVED_SCOPED.
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from fractions import Fraction
from typing import Any, Literal

import sympy as sp
import z3

from axiara.core.errors import ValidationError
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
    collect_denominators_formula,
    collect_symbols_expr,
    collect_symbols_formula,
    format_expr,
    parse_expression,
    parse_formula,
)
from axiara.verify.algebra.witness import (
    eval_expr_exact,
    eval_formula_exact,
    parse_assignment_fraction,
)

logger = logging.getLogger("axiara.verify.algebra")

ENGINE_VERSION = f"axiara-algebra-v2/z3-{z3.get_version_string()}/sympy-{sp.__version__}"


@dataclass(frozen=True)
class SolutionBranch:
    guard: str
    kind: Literal["expression", "none", "all_reals", "predicate"] = "expression"
    solution_expr: str | None = None


@dataclass(frozen=True)
class ObligationResult:
    obligation: str
    status: Literal["PROVED_SCOPED", "DISPROVED", "UNKNOWN", "REJECTED"]
    reason_code: str
    duration_ms: int
    witness: dict[str, Any] | None = None


@dataclass(frozen=True)
class AlgebraCheckReport:
    status: Literal["PROVED_SCOPED", "DISPROVED", "UNKNOWN", "REJECTED"]
    reason_code: str
    engine_version: str
    variable: str
    parameters: list[str]
    denominators: list[str]
    obligations: list[ObligationResult]
    sympy_summary: dict[str, Any]
    canonical_encoding: dict[str, Any]
    branch_overlaps: list[str] = field(default_factory=list)


def _frac_to_z3(frac: Fraction) -> z3.ArithRef:
    # Always produce Real sort so Z3 NEVER performs integer truncating division!
    if frac.denominator == 1:
        return z3.RealVal(frac.numerator)
    return z3.Q(frac.numerator, frac.denominator)


def _expr_to_z3(expr: Expr, env: dict[str, z3.ArithRef], denoms: list[z3.BoolRef]) -> z3.ArithRef:
    if isinstance(expr, NumberExpr):
        return _frac_to_z3(expr.value)
    if isinstance(expr, VarExpr):
        return env[expr.name]
    if isinstance(expr, UnaryExpr):
        val = _expr_to_z3(expr.operand, env, denoms)
        return -val if expr.op == "-" else val
    if isinstance(expr, BinaryExpr):
        left = _expr_to_z3(expr.left, env, denoms)
        right = _expr_to_z3(expr.right, env, denoms)
        if expr.op == "+":
            return left + right
        if expr.op == "-":
            return left - right
        if expr.op == "*":
            return left * right
        if expr.op == "/":
            denoms.append(right != 0)
            return left / right
        if expr.op == "^":
            if not (isinstance(expr.right, NumberExpr) and expr.right.value.denominator == 1):
                raise ValidationError("ALGEBRA_UNSUPPORTED_EXPONENT", "Exponent must be an integer literal")
            exp = int(expr.right.value)
            if exp == 0:
                denoms.append(left != 0)
                return z3.RealVal(1)
            if exp > 0:
                return left**exp
            denoms.append(left != 0)
            return z3.RealVal(1) / (left ** (-exp))
    raise TypeError(f"Unsupported AST node: {type(expr)}")


def _formula_to_z3_kleene(formula: Formula, env: dict[str, z3.ArithRef]) -> tuple[z3.BoolRef, z3.BoolRef]:
    """Encode a formula using exact Kleene 3-valued logic matching `witness.py`.

    Returns `(definitely_true, definitely_false)`.
    An undefined comparison (`1/0 = 1`) has `(False, False)` — neither definitely true nor definitely false!
    """
    if isinstance(formula, BoolConstFormula):
        return (z3.BoolVal(True), z3.BoolVal(False)) if formula.value else (z3.BoolVal(False), z3.BoolVal(True))
    if isinstance(formula, CompareFormula):
        local_denoms: list[z3.BoolRef] = []
        left = _expr_to_z3(formula.left, env, local_denoms)
        right = _expr_to_z3(formula.right, env, local_denoms)
        cmp_expr = {
            "=": left == right,
            "!=": left != right,
            "<": left < right,
            "<=": left <= right,
            ">": left > right,
            ">=": left >= right,
        }[formula.op]
        if local_denoms:
            defined = z3.And(*local_denoms)
            return z3.And(defined, cmp_expr), z3.And(defined, z3.Not(cmp_expr))
        return cmp_expr, z3.Not(cmp_expr)
    if isinstance(formula, NotFormula):
        t, f = _formula_to_z3_kleene(formula.operand, env)
        return f, t
    if isinstance(formula, BoolBinaryFormula):
        lt, lf = _formula_to_z3_kleene(formula.left, env)
        rt, rf = _formula_to_z3_kleene(formula.right, env)
        if formula.op == "AND":
            return z3.And(lt, rt), z3.Or(lf, rf)
        return z3.Or(lt, rt), z3.And(lf, rf)
    raise TypeError(f"Unsupported formula node: {type(formula)}")


def _expr_to_sympy(expr: Expr, env: dict[str, sp.Symbol]) -> sp.Expr:
    if isinstance(expr, NumberExpr):
        return sp.Rational(expr.value.numerator, expr.value.denominator)
    if isinstance(expr, VarExpr):
        return env[expr.name]
    if isinstance(expr, UnaryExpr):
        val = _expr_to_sympy(expr.operand, env)
        return -val if expr.op == "-" else val
    if isinstance(expr, BinaryExpr):
        left = _expr_to_sympy(expr.left, env)
        right = _expr_to_sympy(expr.right, env)
        if expr.op == "+":
            return left + right
        if expr.op == "-":
            return left - right
        if expr.op == "*":
            return left * right
        if expr.op == "/":
            return left / right
        if expr.op == "^":
            if isinstance(expr.right, NumberExpr) and expr.right.value.denominator == 1:
                return left ** int(expr.right.value)
            return left**right
    raise TypeError(f"Unsupported AST node: {type(expr)}")


def _model_value_to_str(val: z3.ExprRef) -> str:
    if z3.is_int_value(val):
        return str(val.as_long())
    if z3.is_rational_value(val):
        frac = val.as_fraction()
        return f"{frac.numerator}/{frac.denominator}" if frac.denominator != 1 else str(frac.numerator)
    if z3.is_algebraic_value(val):
        return str(val.approx(10))
    return str(val)


def _extract_model_assignment(
    model: z3.ModelRef, z3_vars: dict[str, z3.ArithRef]
) -> tuple[dict[str, str], dict[str, Fraction] | None]:
    raw_map: dict[str, str] = {}
    frac_map: dict[str, Fraction] = {}
    all_rational = True
    for name, sym in z3_vars.items():
        val = model.eval(sym, model_completion=True)
        try:
            val_str = _model_value_to_str(val)
        except Exception:
            val_str = str(val)
            all_rational = False
        raw_map[name] = val_str
        frac = parse_assignment_fraction(val_str)
        if frac is None:
            all_rational = False
        else:
            frac_map[name] = frac
    return raw_map, (frac_map if all_rational else None)


def _check_z3(formula: z3.BoolRef, timeout_ms: int) -> tuple[str, z3.ModelRef | None]:
    solver = z3.Solver()
    solver.set("timeout", max(timeout_ms, 100))
    solver.add(formula)
    res = solver.check()
    if res == z3.sat:
        return "sat", solver.model()
    if res == z3.unsat:
        return "unsat", None
    return "unknown", None


def _eval_candidate_branch(
    branch_ast: tuple[Formula, Literal["expression", "none", "all_reals", "predicate"], Expr | Formula | None],
    var_name: str,
    env: dict[str, Fraction],
) -> bool | None:
    guard_ast, kind, target_ast = branch_ast
    g_res = eval_formula_exact(guard_ast, env)
    if not g_res.defined or g_res.value is not True:
        return False if (g_res.defined and g_res.value is False) else None
    if kind == "none":
        return False
    if kind == "all_reals":
        return True
    if kind == "expression" and isinstance(target_ast, Expr):
        rhs = eval_expr_exact(target_ast, env)
        if not rhs.defined or rhs.value is None:
            return None
        return env[var_name] == rhs.value
    if kind == "predicate" and isinstance(target_ast, Formula):
        p_res = eval_formula_exact(target_ast, env)
        if not p_res.defined:
            return None
        return p_res.value
    return None


def _recheck_witness_exact(
    *,
    obligation: str,
    var_name: str,
    domain_asts: list[Formula],
    pred_ast: Formula,
    branch_asts: list[tuple[Formula, Literal["expression", "none", "all_reals", "predicate"], Expr | Formula | None]],
    env: dict[str, Fraction],
) -> tuple[bool, str]:
    """Independently verify a Z3 counterexample witness using pure Fraction Kleene evaluation."""
    for d_ast in domain_asts:
        res = eval_formula_exact(d_ast, env)
        if not res.defined or res.value is not True:
            return False, "domain_not_satisfied"

    if obligation == "guard_coverage":
        any_guard = any(
            (gr := eval_formula_exact(g_ast, env)).defined and gr.value is True
            for g_ast, _k, _t in branch_asts
        )
        return (not any_guard, "guard_uncovered" if not any_guard else "guard_actually_covered")

    if obligation == "branch_expr_defined":
        for g_ast, kind, target_ast in branch_asts:
            gr = eval_formula_exact(g_ast, env)
            if gr.defined and gr.value is True and kind == "expression" and isinstance(target_ast, Expr):
                rhs = eval_expr_exact(target_ast, env)
                if not rhs.defined:
                    return True, "branch_expression_undefined"
        return False, "witness_rejected"

    s_holds = any(_eval_candidate_branch(b_ast, var_name, env) is True for b_ast in branch_asts)
    pr = eval_formula_exact(pred_ast, env)
    pred_true = pr.defined and pr.value is True

    if obligation == "lost_solution":
        ok = pred_true and not s_holds
        return ok, "lost_solution_confirmed" if ok else "witness_rejected"

    if obligation == "spurious_solution":
        if not s_holds:
            return False, "candidate_does_not_claim_witness"
        if not pr.defined:
            return True, "domain_violation_confirmed"
        ok = pr.value is False
        return ok, "spurious_root_confirmed" if ok else "witness_rejected"

    return False, "unknown_obligation"


def verify_algebra_claim(
    *,
    variable: str,
    parameters: list[str],
    predicate: str,
    domain_constraints: list[str],
    candidate_branches: list[SolutionBranch],
    timeout_seconds: int = 10,
) -> AlgebraCheckReport:
    """Verify a guarded candidate solution against a real univariate algebra predicate."""
    all_symbols = frozenset([variable, *parameters])
    param_set = frozenset(parameters)
    if variable in param_set:
        raise ValidationError("ALGEBRA_VAR_PARAM_CONFLICT", "Variable cannot also be listed as a parameter")

    pred_ast = parse_formula(predicate, allowed_symbols=all_symbols)
    domain_asts = [parse_formula(d, allowed_symbols=all_symbols) for d in domain_constraints]
    denom_asts = collect_denominators_formula(pred_ast)
    denom_strs = [format_expr(d) for d in denom_asts]

    if not candidate_branches:
        raise ValidationError("ALGEBRA_NO_CANDIDATE_BRANCHES", "At least one candidate branch is required")

    branch_asts: list[tuple[Formula, Literal["expression", "none", "all_reals", "predicate"], Expr | Formula | None]] = []
    for branch in candidate_branches:
        g_ast = parse_formula(branch.guard, allowed_symbols=param_set)
        if branch.kind == "expression":
            if not branch.solution_expr:
                raise ValidationError("ALGEBRA_MISSING_SOLUTION_EXPR", "Expression branch requires solution_expr")
            t_expr = parse_expression(branch.solution_expr, allowed_symbols=param_set)
            branch_asts.append((g_ast, "expression", t_expr))
        elif branch.kind == "predicate":
            if not branch.solution_expr:
                raise ValidationError("ALGEBRA_MISSING_SOLUTION_EXPR", "Predicate branch requires solution_expr")
            t_form = parse_formula(branch.solution_expr, allowed_symbols=all_symbols)
            branch_asts.append((g_ast, "predicate", t_form))
        else:
            branch_asts.append((g_ast, branch.kind, None))

    z3_vars: dict[str, z3.ArithRef] = {name: z3.Real(name) for name in sorted(all_symbols)}
    x_z3 = z3_vars[variable]

    # Kleene 3-valued domain & predicate encodings
    z3_domain_true_clauses = [_formula_to_z3_kleene(d, z3_vars)[0] for d in domain_asts]
    z3_domain = z3.And(*z3_domain_true_clauses) if z3_domain_true_clauses else z3.BoolVal(True)
    domain_verdict, _ = _check_z3(z3_domain, timeout_ms=max(250, timeout_seconds * 1000))
    if domain_verdict != "sat":
        raise ValidationError("ALGEBRA_DOMAIN_INCONSISTENT_OR_UNKNOWN", "Assumptions are inconsistent or could not be checked")
    z3_pred_true, _z3_pred_false = _formula_to_z3_kleene(pred_ast, z3_vars)

    z3_guards: list[z3.BoolRef] = []
    z3_branch_matches: list[z3.BoolRef] = []
    z3_branch_undef_violations: list[z3.BoolRef] = []

    for g_ast, kind, target_ast in branch_asts:
        z3_g_true, _ = _formula_to_z3_kleene(g_ast, z3_vars)
        z3_guards.append(z3_g_true)
        if kind == "none":
            continue
        if kind == "all_reals":
            z3_branch_matches.append(z3_g_true)
        elif kind == "expression" and isinstance(target_ast, Expr):
            t_denoms: list[z3.BoolRef] = []
            z3_t = _expr_to_z3(target_ast, z3_vars, t_denoms)
            if t_denoms:
                t_def = z3.And(*t_denoms)
                z3_branch_undef_violations.append(z3.And(z3_g_true, z3.Not(t_def)))
                z3_branch_matches.append(z3.And(z3_g_true, t_def, x_z3 == z3_t))
            else:
                z3_branch_matches.append(z3.And(z3_g_true, x_z3 == z3_t))
        elif kind == "predicate" and isinstance(target_ast, Formula):
            z3_t_true, _ = _formula_to_z3_kleene(target_ast, z3_vars)
            z3_branch_matches.append(z3.And(z3_g_true, z3_t_true))

    z3_any_guard = z3.Or(*z3_guards) if z3_guards else z3.BoolVal(False)
    z3_s_true = z3.Or(*z3_branch_matches) if z3_branch_matches else z3.BoolVal(False)

    obligation_specs: list[tuple[str, z3.BoolRef]] = [
        ("guard_coverage", z3.And(z3_domain, z3.Not(z3_any_guard))),
        ("lost_solution", z3.And(z3_domain, z3_pred_true, z3.Not(z3_s_true))),
        ("spurious_solution", z3.And(z3_domain, z3_s_true, z3.Not(z3_pred_true))),
    ]
    if z3_branch_undef_violations:
        obligation_specs.append(
            ("branch_expr_defined", z3.And(z3_domain, z3.Or(*z3_branch_undef_violations)))
        )

    # Informational check for overlapping parameter guards (does not affect soundness).
    branch_overlaps: list[str] = []
    if len(z3_guards) > 1:
        for i in range(len(z3_guards)):
            for j in range(i + 1, len(z3_guards)):
                ov_verdict, _ = _check_z3(z3.And(z3_domain, z3_guards[i], z3_guards[j]), timeout_ms=250)
                if ov_verdict == "sat":
                    branch_overlaps.append(f"branch_{i}_and_branch_{j}")

    per_obl_ms = max(int((timeout_seconds * 1000) / len(obligation_specs)), 250)
    obligations: list[ObligationResult] = []

    for obl_name, z3_query in obligation_specs:
        t0 = time.monotonic()
        verdict, model = _check_z3(z3_query, timeout_ms=per_obl_ms)
        dur = int((time.monotonic() - t0) * 1000)

        if verdict == "unsat":
            obligations.append(
                ObligationResult(
                    obligation=obl_name,
                    status="PROVED_SCOPED",
                    reason_code="Z3_UNSAT",
                    duration_ms=dur,
                )
            )
        elif verdict == "sat" and model is not None:
            raw_assign, frac_assign = _extract_model_assignment(model, z3_vars)
            rechecked = False
            recheck_reason = "non_rational_witness"
            if frac_assign is not None:
                rechecked, recheck_reason = _recheck_witness_exact(
                    obligation=obl_name,
                    var_name=variable,
                    domain_asts=domain_asts,
                    pred_ast=pred_ast,
                    branch_asts=branch_asts,
                    env=frac_assign,
                )
            witness_dict = {
                "witness_kind": "formal_counterexample",
                "failed_obligation": obl_name,
                "assignment": raw_assign,
                "rechecked_independently": rechecked,
                "recheck_reason": recheck_reason,
                "note": "Formal hypothetical assignment (not an observed real-world event)",
            }
            if rechecked:
                obligations.append(
                    ObligationResult(
                        obligation=obl_name,
                        status="DISPROVED",
                        reason_code=recheck_reason.upper(),
                        duration_ms=dur,
                        witness=witness_dict,
                    )
                )
            else:
                obligations.append(
                    ObligationResult(
                        obligation=obl_name,
                        status="UNKNOWN",
                        reason_code="WITNESS_UNCONFIRMED_EXACT",
                        duration_ms=dur,
                        witness=witness_dict,
                    )
                )
        else:
            obligations.append(
                ObligationResult(
                    obligation=obl_name,
                    status="UNKNOWN",
                    reason_code="Z3_UNKNOWN_OR_TIMEOUT",
                    duration_ms=dur,
                )
            )

    # Supplemental SymPy symbolic summary (only for simple low-degree equations)
    sympy_summary: dict[str, Any] = {"available": False}
    try:
        if isinstance(pred_ast, CompareFormula) and pred_ast.op == "=":
            sp_syms = {name: sp.Symbol(name, real=True) for name in sorted(all_symbols)}
            lhs = _expr_to_sympy(pred_ast.left, sp_syms)
            rhs = _expr_to_sympy(pred_ast.right, sp_syms)
            simplified = sp.simplify(lhs - rhs)
            sympy_summary = {"available": True, "normalized_lhs_minus_rhs": str(simplified)}
            if not parameters:
                sol_set = sp.solveset(sp.Eq(lhs, rhs), sp_syms[variable], domain=sp.S.Reals)
                sympy_summary["univariate_solveset"] = str(sol_set)
    except Exception as exc:
        logger.warning("SymPy summary skipped (%s)", type(exc).__name__)
        sympy_summary = {"available": False, "note": f"sympy_summary_failed:{type(exc).__name__}"}

    statuses = {o.status for o in obligations}
    if "DISPROVED" in statuses:
        overall: Literal["PROVED_SCOPED", "DISPROVED", "UNKNOWN", "REJECTED"] = "DISPROVED"
        first_fail = next(o for o in obligations if o.status == "DISPROVED")
        reason = f"FAILED_{first_fail.obligation.upper()}"
    elif "UNKNOWN" in statuses:
        overall = "UNKNOWN"
        first_unk = next(o for o in obligations if o.status == "UNKNOWN")
        reason = first_unk.reason_code
    else:
        overall = "PROVED_SCOPED"
        reason = "ALL_OBLIGATIONS_UNSAT"

    used_syms = collect_symbols_formula(pred_ast)
    for d_ast in domain_asts:
        used_syms |= collect_symbols_formula(d_ast)
    for g_ast, _k, t_ast in branch_asts:
        used_syms |= collect_symbols_formula(g_ast)
        if isinstance(t_ast, Expr):
            used_syms |= collect_symbols_expr(t_ast)
        elif isinstance(t_ast, Formula):
            used_syms |= collect_symbols_formula(t_ast)

    return AlgebraCheckReport(
        status=overall,
        reason_code=reason,
        engine_version=ENGINE_VERSION,
        variable=variable,
        parameters=list(parameters),
        denominators=denom_strs,
        obligations=obligations,
        sympy_summary=sympy_summary,
        canonical_encoding={
            "variable": variable,
            "parameters": sorted(parameters),
            "predicate": predicate,
            "domain_constraints": domain_constraints,
            "branches": [
                {"guard": b.guard, "kind": b.kind, "solution_expr": b.solution_expr}
                for b in candidate_branches
            ],
            "used_symbols": sorted(used_syms),
            "real_domain": True,
        },
        branch_overlaps=branch_overlaps,
    )
