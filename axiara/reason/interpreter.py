"""Plain-English request interpreter for Axiara Ask (`POST /v1/ask`).

Translates natural-language prompts + optional pasted answers + optional CSV data
into typed algebra or SQL verification tasks, plus generates human-readable explanations.
When DeepSeek API key is configured later, this plugs cleanly behind Axiara Shield.
"""

from __future__ import annotations

import csv
import re
from dataclasses import dataclass, field
from datetime import date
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
class DataQuestionContract:
    metric: Literal["fraction", "count", "avg", "sum", "min", "max"] | None = None
    comparison: Literal[">", ">=", "<", "<=", "=", "!="] | None = None
    threshold: float | None = None
    threshold_unit: str | None = None
    threshold_celsius: float | None = None
    value_unit: str = "tenths_c"
    element: str | None = None
    target_date: str | None = None
    accepted_qflags: list[str] = field(default_factory=lambda: [""])
    duplicate_policy: str = "exclude_conflict"
    null_policy: str = "exclude"
    missing_fields: list[str] = field(default_factory=list)
    ambiguities: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return {
            "metric": self.metric,
            "comparison": self.comparison,
            "threshold": self.threshold,
            "threshold_unit": self.threshold_unit,
            "threshold_celsius": self.threshold_celsius,
            "value_unit": self.value_unit,
            "element": self.element,
            "target_date": self.target_date,
            "accepted_qflags": list(self.accepted_qflags),
            "duplicate_policy": self.duplicate_policy,
            "null_policy": self.null_policy,
            "missing_fields": list(self.missing_fields),
            "ambiguities": list(self.ambiguities),
        }

    @property
    def is_complete(self) -> bool:
        return not self.missing_fields and not self.ambiguities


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
    threshold_celsius: float | None = None
    data_contract: DataQuestionContract | None = None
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
        guard = _extract_valid_formula(raw_guard.rstrip(" ,"))
        if not guard:
            return None
        sol_low = raw_sol.strip().lower().rstrip(".")
        if any(phrase in sol_low for phrase in ("no solution", "none", "empty", "undefined", "no real")):
            branches.append({"guard": guard, "kind": "none", "solution_expr": None})
            continue
        if any(phrase in sol_low for phrase in ("all real", "every real", "any real")):
            branches.append({"guard": guard, "kind": "all_reals", "solution_expr": None})
            continue
        # Check `x = expr`
        eq_m = re.match(rf"^\s*{re.escape(variable)}\s*=\s*(.+)$", raw_sol.strip().rstrip(".,"))
        if eq_m:
            expr = _extract_valid_expr(eq_m.group(1))
            if expr:
                branches.append({"guard": guard, "kind": "expression", "solution_expr": expr})
                continue
        form = _extract_valid_formula(raw_sol)
        if form:
            branches.append({"guard": guard, "kind": "predicate", "solution_expr": form})
            continue
        return None
    return branches if branches else None


_COMPARISON_PATTERNS: tuple[tuple[str, Literal[">", ">=", "<", "<=", "=", "!="]], ...] = (
    (r"(?:>=|≥|\bat\s+least\b|\bno\s+less\s+than\b|\bgreater\s+than\s+or\s+equal\s+to\b|\bequal\s+to\s+or\s+greater\s+than\b)", ">="),
    (r"(?:<=|≤|\bat\s+most\b|\bno\s+more\s+than\b|\bless\s+than\s+or\s+equal\s+to\b|\bequal\s+to\s+or\s+less\s+than\b)", "<="),
    (r"(?:!=|≠|\bnot\s+equal\s+to\b)", "!="),
    (r"(?:>|\bexceed\w*\b|\bstrictly\s+above\b|\babove\b|\bover\b|\bgreater\s+than\b|\bhigher\s+than\b|\bwarmer\s+than\b|\bmore\s+than\b)", ">"),
    (r"(?:<|\bstrictly\s+below\b|\bbelow\b|\bunder\b|\bless\s+than\b|\blower\s+than\b|\bcolder\s+than\b|\bcooler\s+than\b|\bfewer\s+than\b)", "<"),
    (r"(?:==|=|\bequal(?:s|\s+to)?\b|\bexactly\b)", "="),
)

_INVERT_COMPARISON: dict[
    Literal[">", ">=", "<", "<=", "=", "!="],
    Literal[">", ">=", "<", "<=", "=", "!="],
] = {
    ">": "<=",
    ">=": "<",
    "<": ">=",
    "<=": ">",
    "=": "!=",
    "!=": "=",
}

_UNIT_OPT_PATTERN = (
    r"(?:\s*(?:°\s*[cCfFkK]|deg(?:rees?)?\s*(?:celsius|fahrenheit|kelvin|[cCfFkK])\b"
    r"|celsius\b|fahrenheit\b|kelvin\b|[cCfFkK]\b))?"
)
_UNIT_REQ_PATTERN = (
    r"\s*(?:°\s*[cCfFkK]|deg(?:rees?)?\s*(?:celsius|fahrenheit|kelvin|[cCfFkK])\b"
    r"|celsius\b|fahrenheit\b|kelvin\b|[cCfFkK]\b)"
)
_NEGATION_WORD_PATTERN = (
    r"(?:not|never|without|cannot|can['’]t|couldn['’]t|wouldn['’]t|shouldn['’]t|won['’]t"
    r"|didn['’]t|doesn['’]t|don['’]t|isn['’]t|aren['’]t|wasn['’]t|weren['’]t"
    r"|hasn['’]t|haven['’]t|hadn['’]t|failed\s+to)"
)
_DIRECT_NEGATION_WORD_RE = re.compile(rf"\b{_NEGATION_WORD_PATTERN}\s+$", flags=re.IGNORECASE)
_DIRECT_NEGATION_SYM_RE = re.compile(rf"\b{_NEGATION_WORD_PATTERN}\s*$", flags=re.IGNORECASE)
_CLAUSE_BOUNDARY_RE = re.compile(r"[,.;:?]|\b(?:and|or|but|while|whereas)\b", flags=re.IGNORECASE)
_CLAUSE_NEGATION_RE = re.compile(
    rf"\b(?:{_NEGATION_WORD_PATTERN}|no|neither|nor|excluding|except|other\s+than)\b",
    flags=re.IGNORECASE,
)
_ALREADY_NEGATED_OP_RE = re.compile(
    r"(?:!=|≠|\bnot\s+equal\s+to\b|\bno\s+less\s+than\b|\bno\s+more\s+than\b)",
    flags=re.IGNORECASE,
)
_RANGE_CONDITION_RE = re.compile(
    rf"\b(?:between|outside(?:\s+of)?)\s+-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s+(?:and|to)\s+-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}"
    rf"|\bfrom\s+-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s+(?:to|through|until|-|–|—)\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}"
    rf"|\bwithin\s+(?:the\s+range\s+|range\s+)?-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s+(?:of|to|and|-|–|—)\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}"
    rf"|\bin\s+the\s+range\s+(?:of\s+)?-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s+(?:to|and|-|–|—)\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}"
    rf"|(?<![\d-])-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s*(?:to|–|—|-)\s*-?\d+(?:\.\d+)?{_UNIT_REQ_PATTERN}"
    rf"|(?<![A-Za-z\d])-?\d+(?:\.\d+)?{_UNIT_REQ_PATTERN}\s*(?:<=|>=|!=|==|<|>|=|≤|≥|≠)"
    rf"|\bin\s*[\[(]\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s*,\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s*[\])]"
    rf"|[\[(]\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s*,\s*-?\d+(?:\.\d+)?{_UNIT_OPT_PATTERN}\s*[\])]{_UNIT_REQ_PATTERN}"
    rf"|\b(?:between|outside(?:\s+of)?)\s+(?:the\s+)?(?:two\s+)?(?:values?|thresholds?|limits?|bounds?|temperatures?|temps?)\b",
    flags=re.IGNORECASE,
)
_TEMP_LITERAL_RE = re.compile(
    r"(?<![A-Za-z\d])-?\d+(?:\.\d+)?\s*(?:°\s*[cCfFkK]|deg(?:rees?)?\s*(?:celsius|fahrenheit|kelvin|[cCfFkK])\b|celsius\b|fahrenheit\b|kelvin\b|[cCfFkK]\b)",
    flags=re.IGNORECASE,
)
_COMP_ONLY_RE = re.compile(
    r"\b(?:exceed\w*|above|over|below|under|greater\s+than|higher\s+than|warmer\s+than|more\s+than"
    r"|less\s+than|lower\s+than|colder\s+than|cooler\s+than|fewer\s+than"
    r"|at\s+least|at\s+most|no\s+less\s+than|no\s+more\s+than|not\s+equal\s+to|equal(?:s|\s+to)?|exactly)\b",
    flags=re.IGNORECASE,
)


def is_valid_iso_date(value: str) -> bool:
    """Return True iff value is a valid YYYY-MM-DD calendar date."""
    if not re.fullmatch(r"\d{4}-\d{2}-\d{2}", value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _detect_ghcn_elements(csv_data: str) -> list[str]:
    """Return sorted unique non-empty values from the `element` column if present."""
    try:
        reader = csv.DictReader(csv_data.splitlines())
        if not reader.fieldnames or "element" not in reader.fieldnames:
            return []
        elems = {
            (row.get("element") or "").strip().upper()
            for row in reader
            if (row.get("element") or "").strip()
        }
        return sorted(elems)
    except csv.Error:
        return []


def _parse_data_question_contract(question_text: str, csv_data: str) -> DataQuestionContract:
    """Extract an explicit, fail-closed data contract from a user question.

    Never silently substitutes default thresholds, dates, comparisons, metrics, or units.
    """
    text = (question_text or "").strip()
    low = text.lower()
    missing: list[str] = []
    ambiguities: list[str] = []

    # 1. Detect unsupported statistical metrics explicitly so they aren't rewritten
    unsupported_metric_m = re.search(
        r"\b(median|mode|percentile|quantile|std|stddev|standard\s+deviation|variance|correlation|slope|trend|histogram)\b",
        low,
    )
    if unsupported_metric_m:
        ambiguities.append(
            f"Unsupported metric '{unsupported_metric_m.group(1)}' — supported metrics are fraction, count, average, sum, min, and max."
        )

    # 2. Extract metric explicitly (no default)
    metric: Literal["fraction", "count", "avg", "sum", "min", "max"] | None = None
    metric_hits: list[Literal["fraction", "count", "avg", "sum", "min", "max"]] = []
    if re.search(r"\b(fraction|proportion|share|ratio|percent|percentage)\b|%", low):
        metric_hits.append("fraction")
    if re.search(r"\b(how\s+many|count|number\s+of)\b", low):
        metric_hits.append("count")
    if re.search(r"\b(average|avg|mean)\b", low):
        metric_hits.append("avg")
    if re.search(r"\b(sum|total)\b", low) and "total number of" not in low:
        metric_hits.append("sum")
    if re.search(r"\b(minimum|min|lowest|coldest)\b", low):
        metric_hits.append("min")
    if re.search(r"\b(maximum|max|highest|warmest|hottest)\b", low):
        metric_hits.append("max")

    if len(metric_hits) == 1:
        metric = metric_hits[0]
    elif len(metric_hits) > 1:
        ambiguities.append(f"Multiple metrics detected ({', '.join(metric_hits)}). Please specify one metric.")
    elif not unsupported_metric_m:
        missing.append("metric")

    # 3. Extract comparison + threshold + unit explicitly (no default)
    comparison: Literal[">", ">=", "<", "<=", "=", "!="] | None = None
    threshold: float | None = None
    threshold_unit: str | None = None
    threshold_celsius: float | None = None

    comp_unit_re = re.compile(
        r"(?P<op>" + "|".join(p for p, _ in _COMPARISON_PATTERNS) + r")"
        r"\s*(?P<num>-?\d+(?:\.\d+)?)"
        r"\s*(?P<unit>°\s*[cCfFkK]|deg(?:rees?)?\s*(?:celsius|fahrenheit|kelvin|[cCfFkK])\b|celsius\b|fahrenheit\b|kelvin\b|[cCfFkK]\b)?",
        flags=re.IGNORECASE,
    )
    comp_matches = list(comp_unit_re.finditer(text))
    # Avoid matching date components like "2024-07-15" as numeric thresholds
    filtered_matches = []
    for m in comp_matches:
        span_end = m.end("num")
        span_start = m.start("num")
        # Reject if the matched number is part of an ISO date
        if re.match(r"-\d{2}\b", text[span_end : span_end + 4]):
            continue
        if span_start > 0 and text[span_start - 1].isdigit():
            continue
        filtered_matches.append(m)

    # Reject range or multi-bound conditions explicitly so they never become unfiltered queries
    range_m = _RANGE_CONDITION_RE.search(text)
    if range_m:
        ambiguities.append(
            f"Range or multi-bound condition '{range_m.group(0).strip()}' is not supported yet — "
            "please specify a single comparison and threshold (for example: > 20°C or <= 30°C)."
        )

    if len(filtered_matches) > 1:
        ambiguities.append("Multiple comparison conditions detected. Please specify a single comparison and threshold.")
    elif len(filtered_matches) == 1 and not range_m:
        m = filtered_matches[0]
        raw_op = m.group("op").lower()
        for pat, sym in _COMPARISON_PATTERNS:
            if re.fullmatch(pat, raw_op, flags=re.IGNORECASE):
                comparison = sym
                break

        # Respect negation/exclusion directly or indirectly preceding the comparison operator.
        clause_prefix = _CLAUSE_BOUNDARY_RE.split(text[: m.start("op")])[-1]
        is_symbolic_op = bool(re.fullmatch(r"[><=!≠≤≥]+", raw_op))
        direct_neg_re = _DIRECT_NEGATION_SYM_RE if is_symbolic_op else _DIRECT_NEGATION_WORD_RE
        direct_neg_m = direct_neg_re.search(clause_prefix)
        negation_invalid = False
        if direct_neg_m:
            earlier_prefix = clause_prefix[: direct_neg_m.start()]
            if _ALREADY_NEGATED_OP_RE.fullmatch(raw_op) or _CLAUSE_NEGATION_RE.search(earlier_prefix):
                ambiguities.append(
                    f"Ambiguous double negation before '{m.group(0).strip()}'. Please rewrite using a single positive comparison."
                )
                comparison = None
                negation_invalid = True
            elif comparison is not None:
                comparison = _INVERT_COMPARISON[comparison]
        elif _CLAUSE_NEGATION_RE.search(clause_prefix):
            ambiguities.append(
                f"Ambiguous negation or exclusion before '{m.group(0).strip()}'. Please rewrite using an explicit comparison."
            )
            comparison = None
            negation_invalid = True

        if not negation_invalid:
            threshold = float(m.group("num"))
            raw_unit = (m.group("unit") or "").strip().lower().replace(" ", "")
            if raw_unit in ("°c", "c", "degc", "degreec", "degreesc", "degcelsius", "degreecelsius", "degreescelsius", "celsius"):
                threshold_unit = "celsius"
                threshold_celsius = threshold
            elif raw_unit in ("°f", "f", "degf", "degreef", "degreesf", "degfahrenheit", "degreefahrenheit", "degreesfahrenheit", "fahrenheit"):
                threshold_unit = "fahrenheit"
                threshold_celsius = round((threshold - 32.0) * 5.0 / 9.0, 6)
            elif raw_unit in ("°k", "k", "degk", "degreek", "degreesk", "degkelvin", "degreekelvin", "degreeskelvin", "kelvin"):
                threshold_unit = "kelvin"
                ambiguities.append("Unit 'K' (Kelvin) is not supported yet — please specify °C or °F.")
            elif raw_unit == "":
                ambiguities.append(
                    f"Unit missing for threshold {threshold:g} — please specify °C or °F."
                )
            else:
                ambiguities.append(f"Unrecognized unit '{m.group('unit')}' for threshold {threshold:g}.")
    elif not range_m:
        # Check if user used a comparison keyword without a number (e.g., "exceeded the threshold")
        comp_only = _COMP_ONLY_RE.search(low)
        temp_lit = _TEMP_LITERAL_RE.search(text)
        if temp_lit and not re.search(r"\b(?:station|id|row|code)\s+$", text[: temp_lit.start()], flags=re.IGNORECASE):
            ambiguities.append(
                f"Unrecognized comparison condition involving '{temp_lit.group(0).strip()}'. "
                "Please specify an explicit comparison and threshold (for example: > 30°C or <= 20°C)."
            )
        elif comp_only or metric == "fraction":
            if comparison is None:
                missing.append("comparison")
            missing.append("threshold")
            missing.append("units")

    # 4. Extract target date explicitly (no default)
    dates = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    target_date: str | None = None
    unique_dates = list(dict.fromkeys(dates))
    invalid_dates = [d for d in unique_dates if not is_valid_iso_date(d)]
    if len(unique_dates) == 1:
        if invalid_dates:
            ambiguities.append(
                f"Invalid date '{unique_dates[0]}'. Please specify a valid calendar date in YYYY-MM-DD format."
            )
        else:
            target_date = unique_dates[0]
    elif len(unique_dates) > 1:
        ambiguities.append(f"Multiple dates detected ({', '.join(unique_dates)}). Please specify one target date (YYYY-MM-DD).")
        if invalid_dates:
            ambiguities.append(
                f"Invalid date(s) detected ({', '.join(invalid_dates)}). Please specify a valid calendar date in YYYY-MM-DD format."
            )
    else:
        missing.append("date")

    # 5. Detect GHCN element explicitly (only infer if CSV contains a single element)
    elem_matches = re.findall(r"\b(TMAX|TMIN|TAVG|PRCP|SNOW|SNWD)\b", text, re.I)
    unique_elements = list(dict.fromkeys(e.upper() for e in elem_matches))
    available_elements = _detect_ghcn_elements(csv_data)
    element: str | None = None
    if len(unique_elements) == 1:
        element = unique_elements[0]
        if available_elements and element not in available_elements:
            ambiguities.append(
                f"Requested element '{element}' is not present in the attached CSV (found: {', '.join(available_elements)})."
            )
    elif len(unique_elements) > 1:
        ambiguities.append(
            f"Multiple elements detected ({', '.join(unique_elements)}). Please specify one element."
        )
    elif len(available_elements) == 1:
        element = available_elements[0]
    elif len(available_elements) > 1:
        ambiguities.append(
            f"CSV contains multiple elements ({', '.join(available_elements)}). Please specify which element to evaluate."
        )
    else:
        element = "TMAX"

    if element and element not in {"TMAX", "TMIN", "TAVG"}:
        ambiguities.append(
            f"Element '{element}' is not a temperature element — units conversion for '{element}' must be specified explicitly."
        )

    return DataQuestionContract(
        metric=metric,
        comparison=comparison,
        threshold=threshold,
        threshold_unit=threshold_unit,
        threshold_celsius=threshold_celsius,
        value_unit="tenths_c",
        element=element,
        target_date=target_date,
        accepted_qflags=[""],
        duplicate_policy="exclude_conflict",
        null_policy="exclude",
        missing_fields=missing,
        ambiguities=ambiguities,
    )


def _format_data_clarification(contract: DataQuestionContract) -> tuple[str, str, list[str]]:
    problems: list[str] = []
    if contract.missing_fields:
        problems.append(f"Missing required details: {', '.join(contract.missing_fields)}.")
    problems.extend(contract.ambiguities)
    summary = (
        "Before running any calculation, Axiara requires an explicit contract so it never answers a different question. "
        + " ".join(problems)
    )
    headline = "Clarify your data question before verification"
    date_ex = contract.target_date or "2024-07-15"
    suggestions = [
        f"What fraction of stations exceeded 30°C on {date_ex}?",
        f"How many stations were below 20°C on {date_ex}?",
        f"What was the average temperature on {date_ex}?",
    ]
    return headline, summary, suggestions


def _extract_csv_and_question(text: str) -> tuple[str | None, str]:
    """Recognize a contiguous table and return `(csv_block, remaining_question)`.

    Pasted tables require identifier-like, unique headers. Quarantine validates
    every subsequent contiguous row, including malformed ones.
    """
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if "," not in line:
            continue
        try:
            header = next(csv.reader([line], strict=True))
        except csv.Error:
            continue
        header = [cell.strip() for cell in header]
        if (
            len(header) < 2
            or len(set(header)) != len(header)
            or not all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", cell) for cell in header)
        ):
            continue
        # A header alone (e.g. "Hello, Axiara") is not table evidence.
        # Require a matching first data row before retaining the full block.
        if i + 1 >= len(lines) or "," not in lines[i + 1]:
            continue
        try:
            first_row = next(csv.reader([lines[i + 1]], strict=True))
        except csv.Error:
            continue
        if len(first_row) != len(header):
            continue
        end = i + 1
        while end < len(lines) and lines[end].strip():
            # Keep every contiguous line, even malformed rows, for quarantine.
            end += 1
        if end - i >= 2:
            csv_block = "\n".join(lines[i:end])
            remaining = "\n".join(lines[:i] + lines[end:]).strip()
            return csv_block, remaining
    return None, text


def _extract_csv_from_text(text: str) -> str | None:
    """Recognize a contiguous table, not merely sentences containing commas."""
    return _extract_csv_and_question(text)[0]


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

    # 1. Check for attached or pasted CSV data (parse contract from question text only, not pasted CSV rows)
    if attachment_content and attachment_content.strip():
        csv_data: str | None = attachment_content.strip()
        question_text = raw_prompt
    else:
        csv_data, question_text = _extract_csv_and_question(raw_prompt)
    if csv_data and "," in csv_data.splitlines()[0]:
        header = csv_data.splitlines()[0]
        is_ghcn_like = "station_id" in header and "obs_date" in header and "element" in header and "value" in header
        if is_ghcn_like:
            contract = _parse_data_question_contract(question_text, csv_data)
            if not contract.is_complete:
                headline, summary, suggestions = _format_data_clarification(contract)
                return InterpretedTask(
                    kind="sql_csv",
                    title=headline,
                    csv_content=csv_data,
                    target_date=contract.target_date,
                    threshold_celsius=contract.threshold_celsius,
                    data_contract=contract,
                    clarification_question=summary,
                    suggestions=suggestions,
                )
            return InterpretedTask(
                kind="sql_csv",
                title=f"Dataset verification ({contract.metric})",
                csv_content=csv_data,
                target_date=contract.target_date,
                threshold_celsius=contract.threshold_celsius,
                data_contract=contract,
            )
        date_m = re.search(r"\b(\d{4}-\d{2}-\d{2})\b", question_text)
        parsed_date = date_m.group(1) if date_m and is_valid_iso_date(date_m.group(1)) else None
        return InterpretedTask(
            kind="sql_csv",
            title="Dataset verification",
            csv_content=csv_data,
            target_date=parsed_date,
            threshold_celsius=None,
            data_contract=None,
        )

    # 2. Try algebra extraction
    norm_prompt = normalize_math_text(raw_prompt)
    norm_answer = normalize_math_text(raw_answer)

    # Split prompt into predicate vs embedded answer if user wrote everything in one box
    pred_source = norm_prompt
    ans_source = norm_answer
    if not ans_source:
        section_m = re.search(
            r"(?im)^\s*(?:proposed answer|my answer|answer|solution)\s*:\s*",
            norm_prompt,
        )
        split_m = re.search(
            r"(?:my answer is|answer:|proposed answer:|solution:|with answer|check if|claim:|with)\s+(.+)$",
            norm_prompt,
            flags=re.IGNORECASE,
        )
        if section_m:
            pred_source = norm_prompt[: section_m.start()].strip()
            ans_source = re.split(
                r"\n\s*\n|\n\s*(?:check|verify|explain|find|please)\b",
                norm_prompt[section_m.end() :],
                maxsplit=1,
                flags=re.IGNORECASE,
            )[0].strip()
        elif split_m:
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

    # Preserve both variable and parameter restrictions; reject undeclared symbols.
    clean_domains: list[str] = []
    for d_str in domain_constraints:
        d_ast = parse_formula(d_str)
        if not collect_symbols_formula(d_ast).issubset(symbols):
            return InterpretedTask(kind="clarification", title="Unknown domain symbol", clarification_question="Please clarify the symbols in the domain restriction.")
        clean_domains.append(d_str)
        assumptions.append(f"Domain restriction: {d_str}")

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
    domain_constraints: list[str] | None = None,
    parameters: list[str] | None = None,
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
            f"The encoded solution matches `{predicate}` within the stated real-valued scope. "
            "The checker found no lost solutions, spurious solutions or uncovered guards in that scope."
        )
    elif status == "DISPROVED":
        obl_name = (failed or {}).get("obligation", "")
        if obl_name == "spurious_solution":
            if witness.get("recheck_reason") == "domain_violation_confirmed":
                headline = "Your answer includes an invalid case where a denominator becomes zero."
                if assignment:
                    parts = ", ".join(f"{k} = {v}" for k, v in sorted(assignment.items()))
                    from fractions import Fraction

                    from axiara.verify.algebra.witness import eval_expr_exact
                    denom_str = None
                    try:
                        env = {k: Fraction(v) for k, v in assignment.items()}
                        for denom in denominators:
                            evaluated = eval_expr_exact(parse_expression(denom), env)
                            if evaluated.defined and evaluated.value == 0:
                                denom_str = denom
                                break
                    except (ValueError, ZeroDivisionError, ValidationError):
                        pass
                    counterexample_text = (
                        f"When {parts}, the original equation is undefined"
                        + (f" because {denom_str} = 0." if denom_str else ".")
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

    elif status == "UNKNOWN":
        headline = "Inconclusive — we could not verify this completely."
        summary = (
            "Axiara abstains rather than guessing. The problem may exceed solver limits or need clearer assumptions."
        )
    else:
        headline = "This request could not be verified as written."
        summary = f"Policy or syntax validation rejected the check ({reason_code})."

    if status == "DISPROVED":
        try:
            from axiara.reason.repair import propose_checked_repair

            corrected_cases = propose_checked_repair(
                predicate=predicate, variable=variable, parameters=parameters or [],
                domain_constraints=domain_constraints or [],
            )
        except Exception:
            corrected_cases = []  # Unsupported repairs are not asserted as verified.

    return {
        "headline": headline,
        "summary": summary,
        "counterexample_text": counterexample_text,
        "counterexample_assignment": assignment or None,
        "corrected_cases": corrected_cases,
    }
