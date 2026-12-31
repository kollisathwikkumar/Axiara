"""Regression tests for independently checked algebra repair proposals."""
import sympy as sp

from axiara.reason.repair import _set_predicate, propose_checked_repair


def repair(predicate, parameters, domain=None):
    return propose_checked_repair(predicate=predicate, variable='x', parameters=parameters, domain_constraints=domain or [])


def test_parameterized_cubic_rational_roots():
    out = repair('(x-a)*(x-b)*(x-1)=0', ['a', 'b'])
    assert len(out) == 1 and all(s in out[0] for s in ('x = (a)', 'x = (b)', 'x = (1)'))


def test_cubic_cube_equality():
    assert 'real_cbrt' in repair('x^3=a^3', ['a'])[0]


def test_vanishing_leading_coefficient_is_explicit():
    out = repair('a*x^3=0', ['a'])
    assert len(out) == 2 and 'all real x' in out[1]


def test_unsolved_radical_and_incomplete_roots_abstain():
    assert 'real_cbrt(a)' in repair('x^3=a', ['a'])[0]
    assert repair('x^3-a*x=0', ['a']) == []


def test_cubic_respects_original_denominator():
    out = repair('((x-b)*(x-1)*(x-2))/(x-a)=0', ['a', 'b'])
    assert out and '!= 0' in out[0]


def test_domain_guard_and_finite_union():
    assert repair('a*x^3=0', ['a'], ['a != 0'])
    out = repair('x^2 > 4', [])
    assert out and ' OR ' in out[0] and '-2' in out[0] and '2' in out[0]


def test_complement_and_intersection_are_rendered():
    x = sp.Symbol('x', real=True)
    excluded = sp.Complement(sp.S.Reals, sp.FiniteSet(1), evaluate=False)
    result = _set_predicate(excluded, x)
    assert result and 'NOT' in result
    intervals = sp.Intersection(sp.Interval(0, 2), sp.Interval(1, 3), evaluate=False)
    assert 'AND' in _set_predicate(intervals, x)


def test_failed_checker_never_returns_repair(monkeypatch):
    from types import SimpleNamespace

    import axiara.reason.repair as module
    monkeypatch.setattr(module, 'run_algebra_isolated', lambda **kwargs: SimpleNamespace(status='UNKNOWN'))
    assert module._propose_checked_repair(predicate='x^3=a^3', variable='x', parameters=['a'], domain_constraints=[]) == []


def test_real_cube_root_scaled_and_shifted():
    assert 'real_cbrt(a/2)' in repair('2*x^3=a', ['a'])[0]
    assert '(b) + real_cbrt(a)' in repair('(x-b)^3=a', ['a', 'b'])[0]
    assert 'real_cbrt(2)' in repair('x^3=2', [])[0]


def test_real_cube_root_respects_domain_and_sign():
    out = repair('x^3=a', ['a'], ['x > 0'])
    assert out and 'provided it lies in the stated domain; otherwise no solution' in out[0]
    assert 'real_cbrt(-a)' in repair('x^3=-a', ['a'])[0]


def test_real_cube_root_division_by_parameter_abstains():
    assert repair('x^3=1/a', ['a']) == []


def test_cube_root_checker_unknown_fails_closed(monkeypatch):
    from types import SimpleNamespace

    import axiara.reason.repair as module
    monkeypatch.setattr(module, 'run_algebra_isolated', lambda **kwargs: SimpleNamespace(status='UNKNOWN'))
    assert module._propose_checked_repair(predicate='x^3=a', variable='x', parameters=['a'], domain_constraints=[]) == []


def test_parameter_coefficient_and_degenerate_cases():
    result = repair('a*x^3=b', ['a', 'b'])
    assert len(result) == 3
    assert 'real_cbrt(b/a)' in result[0]
    assert 'all real x' in result[1] and 'no solution' in result[2]
