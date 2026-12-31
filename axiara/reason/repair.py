"""Conservative algebra repair proposals, accepted only after independent verification."""
from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import sympy as sp
import z3

from axiara.verify.algebra.checker import SolutionBranch, _expr_to_sympy
from axiara.verify.algebra.parser import CompareFormula, collect_denominators_formula, parse_formula
from axiara.verify.algebra.worker import run_algebra_isolated


def _set_predicate(result: sp.Set, x: sp.Symbol) -> str | None:
    """Translate supported exact real sets into the restricted formula grammar."""
    if result == sp.S.Reals:
        return 'true'
    if result == sp.S.EmptySet:
        return 'false'
    if isinstance(result, sp.FiniteSet):
        if len(result) > 8 or not all(v.is_Rational for v in result):
            return None
        return ' OR '.join(f'{x} = {v}' for v in result)
    if isinstance(result, sp.Interval):
        terms = []
        if result.start != -sp.oo:
            if not result.start.is_Rational:
                return None
            terms.append(f'{x} {">" if result.left_open else ">="} {result.start}')
        if result.end != sp.oo:
            if not result.end.is_Rational:
                return None
            terms.append(f'{x} {"<" if result.right_open else "<="} {result.end}')
        return ' AND '.join(terms) or 'true'
    if isinstance(result, sp.Complement):
        base = _set_predicate(result.args[0], x)
        excluded = _set_predicate(result.args[1], x)
        return f'({base}) AND NOT ({excluded})' if base and excluded else None
    if isinstance(result, sp.Intersection):
        parts = [_set_predicate(arg, x) for arg in result.args]
        return ' AND '.join(f'({p})' for p in parts) if all(parts) else None
    if isinstance(result, sp.Union):
        parts = [_set_predicate(arg, x) for arg in result.args]
        return ' OR '.join(f'({p})' for p in parts) if all(parts) else None
    return None


def _propose_checked_repair(*, predicate: str, variable: str, parameters: list[str], domain_constraints: list[str]) -> list[str]:
    """Return verified guarded cases or an empty list for unsupported expressions."""
    symbols = {name: sp.Symbol(name, real=True) for name in [variable, *parameters]}
    ast = parse_formula(predicate, allowed_symbols=frozenset(symbols))
    if not isinstance(ast, CompareFormula):
        return []
    x = symbols[variable]
    lhs = _expr_to_sympy(ast.left, symbols)
    rhs = _expr_to_sympy(ast.right, symbols)
    branches: list[SolutionBranch]
    # A real cube root is defined as the unique real number whose cube is
    # its argument. Express the candidate in the existing polynomial grammar;
    # the displayed cbrt notation is a presentation of that checked set.
    if ast.op == "=" and not collect_denominators_formula(ast):
        try:
            cube_poly = sp.Poly(lhs - rhs, x)
            coeffs = cube_poly.all_coeffs()
            if (cube_poly.degree() == 3 and coeffs[1] == 0 and coeffs[2] == 0
                    and coeffs[0].free_symbols and not coeffs[0].has(x)):
                leading = str(coeffs[0])
                constant = str(coeffs[3])
                radicand = str(sp.cancel(-coeffs[3] / coeffs[0]))
                branches = [
                    SolutionBranch(guard=f"({leading}) != 0", kind="predicate", solution_expr=f"{variable}^3 = ({radicand})"),
                    SolutionBranch(guard=f"({leading}) = 0 AND ({constant}) = 0", kind="all_reals"),
                    SolutionBranch(guard=f"({leading}) = 0 AND ({constant}) != 0", kind="none"),
                ]
                u, v = z3.Reals("repair_cube_u repair_cube_v")
                solver = z3.Solver()
                solver.set(timeout=1500)
                solver.add(u**3 == v**3, u != v)
                if solver.check() != z3.unsat:
                    return []
                report = run_algebra_isolated(variable=variable, parameters=parameters, predicate=predicate,
                                              domain_constraints=domain_constraints, candidate_branches=branches, timeout_seconds=5)
                if report.status != "PROVED_SCOPED":
                    return []
                display = [
                    f"If {leading} != 0: {variable} = real_cbrt({radicand}) if it lies in the stated domain; otherwise no solution.",
                    f"If {leading} = 0 and {constant} = 0: all real {variable} in the stated domain.",
                    f"If {leading} = 0 and {constant} != 0: no solution.",
                ]
                if coeffs[3] == 0:
                    display = [display[0], f"If {leading} = 0: all real {variable} in the stated domain."]
                display[0] += " real_cbrt is the unique real cube root."
                return display
            if cube_poly.degree() == 3 and coeffs[0].is_Rational and coeffs[0] != 0:
                shift = sp.cancel(-coeffs[1] / (3 * coeffs[0]))
                shifted = sp.Poly(sp.expand(cube_poly.as_expr().subs(x, x + shift)), x)
                shifted_coeffs = shifted.all_coeffs()
                if shifted_coeffs[1] == 0 and shifted_coeffs[2] == 0:
                    radicand = str(-shifted_coeffs[3] / shifted_coeffs[0])
                    formula = f"({variable} - ({shift}))^3 = ({radicand})"
                    # Prove injectivity separately. UNKNOWN never authorizes output.
                    u, v = z3.Reals("repair_cube_u repair_cube_v")
                    solver = z3.Solver()
                    solver.set(timeout=1500)
                    solver.add(u**3 == v**3, u != v)
                    if solver.check() != z3.unsat:
                        return []
                    report = run_algebra_isolated(
                        variable=variable, parameters=parameters, predicate=predicate,
                        domain_constraints=domain_constraints,
                        candidate_branches=[SolutionBranch(guard="true", kind="predicate", solution_expr=formula)],
                        timeout_seconds=5,
                    )
                    if report.status == "PROVED_SCOPED":
                        root = f"real_cbrt({radicand})" if shift == 0 else f"({shift}) + real_cbrt({radicand})"
                        return [f"{variable} = {root}, provided it lies in the stated domain; otherwise no solution. real_cbrt is the unique real cube root."]
                    return []
        except (sp.PolynomialError, ValueError, TypeError):
            pass
    if parameters:
        if ast.op != "=":
            return []
        # Cancellation is only a proposal: preserve every original denominator,
        # and have the independent verifier check all resulting branches.
        numerator, _ = sp.fraction(sp.cancel(lhs - rhs))
        poly = sp.Poly(numerator, x)
        if poly.degree() == 3:
            # Candidate roots are a proposal only: omit roots that cannot be
            # represented as rational parameter expressions. The checker must
            # prove completeness, including exceptional parameter values.
            roots = sp.solve(poly.as_expr(), x, cubics=False, quartics=False)
            pars = [symbols[p] for p in parameters]
            rational_roots = [r for r in roots if r.is_rational_function(*pars) and not r.has(sp.I) and r.is_real is not False]
            if not rational_roots:
                return []
            roots_formula = ' OR '.join(f'{variable} = ({r})' for r in rational_roots)
            denoms = collect_denominators_formula(ast)
            from axiara.verify.algebra.parser import format_expr
            restrictions = [f'({format_expr(d)}) != 0' for d in denoms]
            formula = f'({roots_formula})' + ''.join(f' AND ({r})' for r in restrictions)
            content, _ = sp.factor_list(numerator, x)
            content_str = str(content)
            conditional = bool(content.free_symbols)
            defined = ' AND '.join(restrictions) if restrictions else 'true'
            if conditional:
                branches = [
                    SolutionBranch(guard=f'({content_str}) != 0', kind='predicate', solution_expr=formula),
                    SolutionBranch(guard=f'({content_str}) = 0', kind='predicate', solution_expr=defined),
                ]
                display = [f'If {content_str} != 0: {formula}', f'If {content_str} = 0: ' + (f'all real {variable} in the stated domain' if not restrictions else f'{defined} (within the stated domain)')]
            else:
                branches = [SolutionBranch(guard='true', kind='predicate', solution_expr=formula)]
                display = [f'{formula} (within the stated domain)']
            report = run_algebra_isolated(variable=variable, parameters=parameters, predicate=predicate,
                                          domain_constraints=domain_constraints, candidate_branches=branches, timeout_seconds=5)
            return display if report.status == 'PROVED_SCOPED' else []
        if poly.degree() != 1:
            return []
        a, b = map(str, poly.all_coeffs())
        root = f'-({b})/({a})'
        denoms_sym: list[sp.Expr] = [_expr_to_sympy(d, symbols) for d in collect_denominators_formula(ast)]
        sub_val = -poly.all_coeffs()[1] / poly.all_coeffs()[0]
        valid = ' AND '.join(f'({d.subs(x, sub_val)!s}) != 0' for d in denoms_sym)
        invalid = ' OR '.join(f'({d.subs(x, sub_val)!s}) = 0' for d in denoms_sym)
        denoms = denoms_sym
        branches = [SolutionBranch(guard=f'({a}) != 0' + (f' AND ({valid})' if valid else ''), kind='expression', solution_expr=root)]
        display = [f'If {a} != 0' + (f' and {valid}' if valid else '') + f': {variable} = {root}']
        if invalid:
            branches.append(SolutionBranch(guard=f'({a}) != 0 AND ({invalid})', kind='none'))
            display.append(f'If {a} != 0 and ({invalid}): no solution')
        guard_zero = f'({a}) = 0 AND ({b}) = 0'
        if denoms:
            defined = ' AND '.join(f'({d}) != 0' for d in denoms)
            branches.append(SolutionBranch(guard=guard_zero, kind='predicate', solution_expr=defined))
            display.append(f'If {a} = 0 and {b} = 0: all {variable} satisfying {defined} within the stated domain')
        else:
            branches.append(SolutionBranch(guard=guard_zero, kind='all_reals'))
            display.append(f'If {a} = 0 and {b} = 0: all real {variable} in the stated domain')
        branches.append(SolutionBranch(guard=f'({a}) = 0 AND ({b}) != 0', kind='none'))
        display.append(f'If {a} = 0 and {b} != 0: no solution')
    else:
        relation = {"=": sp.Eq, "!=": sp.Ne, "<": sp.Lt, "<=": sp.Le, ">": sp.Gt, ">=": sp.Ge}[ast.op](lhs, rhs)
        result = sp.solveset(relation, x, domain=sp.S.Reals) if ast.op == "=" else sp.solve_univariate_inequality(relation, x, relational=False)
        form = _set_predicate(result, x)
        if form is None:
            return []
        branches = [SolutionBranch(guard='true', kind='predicate', solution_expr=form)]
        display = [f'{form} (within the stated domain)']
    report = run_algebra_isolated(variable=variable, parameters=parameters, predicate=predicate,
                                  domain_constraints=domain_constraints, candidate_branches=branches, timeout_seconds=5)
    if report.status != 'PROVED_SCOPED':
        return []
    if parameters and poly.LC().is_number and poly.LC().is_zero is False:
        display = display[:-2]
        display = [line.replace(f'If {a} != 0 and ', 'If ').replace(f'If {a} != 0: ', '') for line in display]
    return display


def propose_checked_repair(*, predicate: str, variable: str, parameters: list[str], domain_constraints: list[str]) -> list[str]:
    """Generate and check proposals outside the API process under a deadline with process-tree cleanup."""
    import os
    import signal
    import tempfile

    payload = dict(predicate=predicate, variable=variable, parameters=parameters, domain_constraints=domain_constraints)
    script = """import json, resource, sys
for lim, val in (
    (resource.RLIMIT_CPU, (8, 8)),
    (resource.RLIMIT_AS, (536870912, 536870912)),
    (resource.RLIMIT_CORE, (0, 0)),
    (resource.RLIMIT_FSIZE, (16 * 1024 * 1024, 16 * 1024 * 1024)),
):
    try:
        resource.setrlimit(lim, val)
    except (ValueError, OSError):
        pass
from axiara.reason.repair import _propose_checked_repair
try: print(json.dumps(_propose_checked_repair(**json.load(sys.stdin))))
except Exception: print('[]')
"""
    pkg_root = str(Path(__file__).resolve().parents[2])
    try:
        with tempfile.TemporaryDirectory(prefix="axiara_rep_") as stage_dir:
            proc = subprocess.Popen(  # noqa: S603
                [sys.executable, "-c", script],
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
                cwd=stage_dir,
                close_fds=True,
                start_new_session=True,
                env={
                    "PATH": "/usr/bin:/bin",
                    "PYTHONDONTWRITEBYTECODE": "1",
                    "PYTHONPATH": pkg_root,
                    "HOME": stage_dir,
                    "TMPDIR": stage_dir,
                },
            )
            try:
                stdout_text, _ = proc.communicate(input=json.dumps(payload), timeout=12)
            except subprocess.TimeoutExpired:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError, OSError):
                    proc.kill()
                proc.communicate(timeout=2)
                return []
        result = json.loads(stdout_text) if proc.returncode == 0 else []
        return result if isinstance(result, list) and all(isinstance(v, str) for v in result) else []
    except (ValueError, OSError):
        return []
