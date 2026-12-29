"""Plain-English request interpreter for Axiara Ask (`POST /v1/ask`).

Translates natural-language prompts + optional pasted answers + optional CSV data
into typed algebra or SQL verification tasks, plus generates human-readable explanations.
When DeepSeek API key is configured later, this plugs cleanly behind Axiara Shield.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any, Literal

from axiara.core.errors import ValidationError
from axiara.verify.algebra.parser import (
    collect_denominators_formula,
    collect_symbols_formula,
    format_expr,
    parse_expression,
    parse_formula,
)

# Normalize unicode math characters pasted from papers/Claude/ChatGPT
_MATH_REPLACEMENTS = (
    ("²", "^2"),
    ("³", "^3"),
    ("⁴", "^4"),
    ("−", "-"),
    ("–", "-"),
    ("—", "-"),
    ("×", "*"),
    ("·", "*"),
    ("÷", "/"),
    ("≠", "!="),
    ("≤", "<="),
    ("≥", ">="),
    ("⇒", "->"),
    ("→", "->"),
    ("∨", " OR "),
    ("∧", " AND "),
)

_COMPARISON_TOKEN_RE = re.compile(
    r"([A-Za-z0-9_()\s+\-*/^.,]+?(?:!=|<=|>=|=|<|>)[A-Za-z0-9_()\s+\-*/^.,]+)"
)


def normalize_math_text(text: str) -> str:
    out = text
    for old, new in _MATH_REPLACEMENTS:
        out = out.replace(old, new)
    # Normalize textbook implicit multiplication like `2a` -> `2*a` (avoiding scientific `1e5`)
    out = re.sub(r"(\d)([A-DF-Za-df-z])", r"\1*\2", out)
    return out


@dataclass(frozen=True)
class InterpretedTask:
    kind: Literal["algebra", "sql_csv", "clarification"]
    title: str
    # Algebra fields
    variable: str = "x"
    parameters: list[str] = field(default_factory=list)
    predicate: str = ""
    domain_constraints: list[str] = field(default_factory=list)
    candidate_branches: list[dict[str, Any]] = field(default_factory=list)
    assumptions: list[str] = field(default_factory=list)
    # SQL fields
    csv_content: str | None = None
    target_date: str | None = None
    threshold_celsius: float = 30.0
    # Clarification
    clarification_question: str | None = None
    suggestions: list[str] = field(default_factory=list)


def _pick_variable_and_params(symbols: set[str]) -> tuple[str, list[str]]:
    if not symbols:
        return "x", []
    for preferred in ("x", "y", "t", "z", "n"):
        if preferred in symbols:
            return preferred, sorted(symbols - {preferred})
    ordered = sorted(symbols)
    return ordered[-1], ordered[:-1]


def _extract_valid_formula(raw: str) -> str | None:
    cleaned = raw.strip().rstrip(".,;:")
    try:
        parse_formula(cleaned)
        return cleaned
    except ValidationError:
        return None


def _extract_valid_expr(raw: str) -> str | None:
    cleaned = raw.strip().rstrip(".,;:")
    try:
        parse_expression(cleaned)
        return cleaned
    except ValidationError:
        return None


def _try_parse_guarded_answer(answer_text: str, variable: str) -> list[dict[str, Any]] | None:
    """Parse guarded answers like: 'if b != 2*a then x = b - a; if b = 2*a then no solution'."""
    text = normalize_math_text(answer_text)
    case_matches = re.findall(
        r"(?:if|when|case\s*\d*:?)\s*([^;:\n]+?)\s*(?:then|->|:)\s*([^;\n|]+)",
        text,
        flags=re.IGNORECASE,
    )
    if not case_matches:
        return None
    branches: list[dict[str, Any]] = []
    for raw_guard, raw_sol in case_matches:
        guard = _extract_valid_formula(raw_guard)
        if not guard:
            continue
        sol_low = raw_sol.strip().lower().rstrip(".")
        if any(phrase in sol_low for phrase in ("no solution", "none", "empty", "undefined", "no real")):
            branches.append({"guard": guard, "kind": "none", "solution_expr": None})
            continue
        if any(phrase in sol_low for phrase in ("all real", "every real", "any real")):
            branches.append({"guard": guard, "kind": "all_reals", "solution_expr": None})
            continue
        # Check `x = expr`
        eq_m = re.match(rf"^\s*{re.escape(variable)}\s*=\s*(.+)$", raw_sol.strip())
        if eq_m:
            expr = _extract_valid_expr(eq_m.group(1))
            if expr:
                branches.append({"guard": guard, "kind": "expression", "solution_expr": expr})
                continue
        form = _extract_valid_formula(raw_sol)
        if form:
            branches.append({"guard": guard, "kind": "predicate", "solution_expr": form})
    return branches if branches else None


def _extract_csv_from_text(text: str) -> str | None:
    lines = [ln.strip() for ln in text.strip().splitlines() if ln.strip()]
    csv_lines: list[str] = []
    for ln in lines:
        if ln.count(",") >= 2:
            csv_lines.append(ln)
        elif csv_lines:
            break
    if len(csv_lines) >= 2:
        return "\n".join(csv_lines)
    return None


def interpret_user_prompt(
    prompt: str,
    *,
    proposed_answer: str | None = None,
    attachment_content: str | None = None,
) -> InterpretedTask:
    """Deterministically interpret a natural-language verification request."""
    raw_prompt = (prompt or "").strip()
    raw_answer = (proposed_answer or "").strip()
    combined = f"{raw_prompt}\n{raw_answer}".strip()
    if not combined and not attachment_content:
        return InterpretedTask(
            kind="clarification",
            title="Need a question or claim",
            clarification_question="What equation, answer, or dataset would you like me to verify?",
            suggestions=[
                "Verify (x² − a²)/(x − a) = b with answer x = b − a",
                "Check x² = 4 with answer x = 2",
                "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
            ],
        )

    # 1. Check for attached or pasted CSV data
    csv_data = (attachment_content or "").strip() or _extract_csv_from_text(raw_prompt)
    if csv_data and "," in csv_data.splitlines()[0]:
        date_m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", combined)
        thresh_m = re.search(r"(?:>|exceed\w*|above|over)\s*(-?\d+(?:\.\d+)?)\s*(?:°|deg|c\b)?", combined, re.I)
        return InterpretedTask(
            kind="sql_csv",
            title="Dataset verification",
            csv_content=csv_data,
            target_date=date_m.group(1) if date_m else None,
            threshold_celsius=float(thresh_m.group(1)) if thresh_m else 30.0,
        )

    # 2. Try algebra extraction
    norm_prompt = normalize_math_text(raw_prompt)
    norm_answer = normalize_math_text(raw_answer)

    # Split prompt into predicate vs embedded answer if user wrote everything in one box
    pred_source = norm_prompt
    ans_source = norm_answer
    if not ans_source:
        split_m = re.search(
            r"(?:my answer is|answer:|proposed answer:|solution:|with answer|check if|claim:|with)\s+(.+)$",
            norm_prompt,
            flags=re.IGNORECASE,
        )
        if split_m:
            pred_source = norm_prompt[: split_m.start()].strip()
            ans_source = split_m.group(1).strip()
        elif ":" in norm_prompt and ("if " in norm_prompt.lower() or "when " in norm_prompt.lower()):
            left, right = norm_prompt.split(":", 1)
            pred_source, ans_source = left.strip(), right.strip()

    # Extract domain hint from prompt (e.g., "for a > 0")
    domain_constraints: list[str] = []
    dom_m = re.search(r"\bfor\s+([A-Za-z_][A-Za-z0-9_]*\s*(?:!=|<=|>=|<|>|=)\s*[0-9A-Za-z_+\-*/^]+)", pred_source, re.I)
    if dom_m:
        valid_dom = _extract_valid_formula(dom_m.group(1))
        if valid_dom:
            domain_constraints.append(valid_dom)
            pred_source = (pred_source[: dom_m.start()] + " " + pred_source[dom_m.end() :]).strip()

    # Find the main predicate formula in pred_source
    predicate: str | None = None
    for candidate in _COMPARISON_TOKEN_RE.findall(pred_source):
        # Strip leading English verbs like "Solve ", "Verify ", "Check "
        stripped = re.sub(
            r"^(?:please\s+)?(?:solve|verify|check|prove|test|evaluate|is|that|for|equation|inequality|the|claim)\s+",
            "",
            candidate.strip(),
            flags=re.IGNORECASE,
        )
        while re.match(r"^(?:please|solve|verify|check|prove|test|evaluate|is|that|for|equation|the|claim)\s+", stripped, re.I):
            stripped = re.sub(
                r"^(?:please|solve|verify|check|prove|test|evaluate|is|that|for|equation|the|claim)\s+",
                "",
                stripped,
                flags=re.IGNORECASE,
            )
        valid = _extract_valid_formula(stripped)
        if valid:
            predicate = valid
            break

    if predicate is None:
        return InterpretedTask(
            kind="clarification",
            title="Could you share the exact equation or data?",
            clarification_question=(
                "I couldn't extract a formal equation or CSV dataset from your message. "
                "Paste the equation and proposed answer (or attach a CSV file) and I'll investigate it."
            ),
            suggestions=[
                "Verify (x² − a²)/(x − a) = b with answer x = b − a",
                "Check x² = 4 with answer x = 2",
                "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
            ],
        )

    pred_ast = parse_formula(predicate)
    symbols = collect_symbols_formula(pred_ast)
    variable, parameters = _pick_variable_and_params(symbols)
    denoms = [format_expr(d) for d in collect_denominators_formula(pred_ast)]
    assumptions = ["All variables and parameters range over real numbers."]
    for d in denoms:
        assumptions.append(f"Expression requires {d} ≠ 0 (domain constraint preserved before cancellation).")

    # Filter domain_constraints to parameter-only formulas
    param_set = set(parameters)
    clean_domains: list[str] = []
    for d_str in domain_constraints:
        d_ast = parse_formula(d_str)
        if collect_symbols_formula(d_ast).issubset(param_set):
            clean_domains.append(d_str)

    # Parse proposed answer into candidate_branches
    branches: list[dict[str, Any]] = []
    if ans_source:
        guarded = _try_parse_guarded_answer(ans_source, variable)
        if guarded:
            branches = guarded
        else:
            # Handle "x = 2 or x = -2"
            cleaned_ans = re.sub(r"^(?:then|is|answer|solution)\s+", "", ans_source.strip(), flags=re.I)
            or_form = _extract_valid_formula(cleaned_ans)
            if or_form and (" or " in cleaned_ans.lower() or (variable not in parameters and not re.match(rf"^{re.escape(variable)}\s*=", cleaned_ans))):
                branches = [{"guard": "true", "kind": "predicate", "solution_expr": or_form}]
            else:
                eq_m = re.match(rf"^\s*{re.escape(variable)}\s*=\s*(.+)$", cleaned_ans)
                if eq_m:
                    expr = _extract_valid_expr(eq_m.group(1))
                    if expr:
                        branches = [{"guard": "true", "kind": "expression", "solution_expr": expr}]
                else:
                    expr = _extract_valid_expr(cleaned_ans)
                    if expr:
                        branches = [{"guard": "true", "kind": "expression", "solution_expr": expr}]

    if not branches:
        return InterpretedTask(
            kind="clarification",
            title="Include the proposed answer to verify",
            clarification_question=(
                f"I understood the equation `{predicate}` (solving for `{variable}`). "
                "What proposed answer would you like me to check?"
            ),
            suggestions=[
                f"Verify {predicate} with answer {variable} = b - a" if parameters else f"Check {predicate} with answer {variable} = 2",
                "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
            ],
        )

    return InterpretedTask(
        kind="algebra",
        title=f"Verify {predicate}",
        variable=variable,
        parameters=parameters,
        predicate=predicate,
        domain_constraints=clean_domains,
        candidate_branches=branches,
        assumptions=assumptions,
    )


def build_human_explanation(
    *,
    status: str,
    reason_code: str,
    predicate: str,
    variable: str,
    denominators: list[str],
    obligations: list[dict[str, Any]],
) -> dict[str, Any]:
    """Produce clear, plain-English headline, summary, counterexample, and corrected cases."""
    failed = next((o for o in obligations if o.get("status") == "DISPROVED"), None)
    witness = (failed or {}).get("witness") or {}
    assignment = witness.get("assignment") or {}

    counterexample_text: str | None = None
    corrected_cases: list[str] = []

    if status == "PROVED_SCOPED":
        headline = "Verified — your answer holds under the stated assumptions."
        summary = (
            f"Axiara independently checked every branch, edge case, and domain restriction for `{predicate}` "
            "over the real numbers. No missing solutions, spurious roots, or uncovered cases were found."
        )
    elif status == "DISPROVED":
        obl_name = (failed or {}).get("obligation", "")
        if obl_name == "spurious_solution":
            if witness.get("recheck_reason") == "domain_violation_confirmed":
                headline = "Your answer includes an invalid case where a denominator becomes zero."
                if assignment:
                    parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                    denom_str = denominators[0] if denominators else "a denominator"
                    counterexample_text = (
                        f"When {parts}, the proposed solution violates the domain because {denom_str} = 0 "
                        "(making the original equation undefined)."
                    )
            else:
                headline = "Your answer produces a solution that does not satisfy the equation."
                if assignment:
                    parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                    counterexample_text = f"Substituting {parts} breaks the original condition `{predicate}`."
            summary = "An independent counterexample check reproduced this failure directly on the original equation."
        elif obl_name == "lost_solution":
            headline = "Your answer is missing a valid solution."
            if assignment:
                parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                counterexample_text = f"At {parts}, the original equation holds, but your answer leaves it out."
            summary = "Check for additional roots (such as negative roots or parameter boundary cases)."
        elif obl_name == "guard_coverage":
            headline = "Your answer is missing at least one parameter case."
            if assignment:
                parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                counterexample_text = f"None of your stated conditions cover {parts}."
            summary = "Add explicit cases so every valid parameter combination is handled."
        elif obl_name == "branch_expr_defined":
            headline = "One of your solution expressions divides by zero inside its own case."
            if assignment:
                parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                counterexample_text = f"When {parts}, the branch condition holds, but the formula for `{variable}` is undefined."
            summary = "Split out the zero-denominator parameter case separately."
        else:
            headline = "We found an issue with the proposed answer."
            summary = f"Verification stopped with code `{reason_code}`."

        # Helpful exact repair hint for the classic rational cancellation pattern `(x^2 - a^2)/(x - a) = b`
        compact_pred = predicate.replace(" ", "")
        if "x^2-a^2" in compact_pred and "x-a" in compact_pred and "=b" in compact_pred:
            headline = "Your answer is missing one parameter case."
            corrected_cases = [
                "Case 1: b ≠ 2a  →  x = b − a",
                "Case 2: b = 2a  →  No solution (would make x − a = 0)",
            ]
            counterexample_text = (
                "When a = 1 and b = 2, x = b − a gives x = 1, which makes the denominator (x − a) equal zero. "
                + (f"(Solver also confirmed witness: {', '.join(f'{k} = {v}' for k, v in sorted(assignment.items()))}.)" if assignment else "")
            )
    elif status == "UNKNOWN":
        headline = "Inconclusive — we could not verify this completely."
        summary = (
            "Axiara abstains rather than guessing. The problem may exceed solver limits or need clearer assumptions."
        )
    else:
        headline = "This request could not be verified as written."
        summary = f"Policy or syntax validation rejected the check ({reason_code})."

    return {
        "headline": headline,
        "summary": summary,
        "counterexample_text": counterexample_text,
        "counterexample_assignment": assignment or None,
        "corrected_cases": corrected_cases,
    }
