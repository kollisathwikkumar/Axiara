"""Regression tests for routing pasted questions and tabular data."""

from axiara.reason.interpreter import _extract_csv_from_text, interpret_user_prompt
from axiara.verify.algebra.checker import SolutionBranch, verify_algebra_claim


def test_multiline_algebra_with_comma_separated_instructions_is_not_csv() -> None:
    prompt = """Verify the following proposed solution over the real numbers:

(a*x - b)/(x - c) = d

Proposed answer:
If a != d, then x = (b - c*d)/(a - d).
If a = d, then no solution.

Check all parameter combinations, domain restrictions,
missing solutions, invalid solutions, and boundary cases."""
    assert _extract_csv_from_text(prompt) is None
    task = interpret_user_prompt(prompt)
    assert task.kind == "algebra"
    assert task.predicate == "(a*x - b)/(x - c) = d"
    assert len(task.candidate_branches) == 2
    report = verify_algebra_claim(
        variable=task.variable,
        parameters=task.parameters,
        predicate=task.predicate,
        domain_constraints=task.domain_constraints,
        candidate_branches=[SolutionBranch(**b) for b in task.candidate_branches],
        timeout_seconds=5,
    )
    assert report.status == "DISPROVED"


def test_pasted_csv_is_recognized() -> None:
    prompt = "Analyze this data:\n\nname,value\nAlice,12\nBob,18"
    assert _extract_csv_from_text(prompt) == "name,value\nAlice,12\nBob,18"
    assert interpret_user_prompt(prompt).kind == "sql_csv"


def test_comma_separated_prose_is_not_csv() -> None:
    assert _extract_csv_from_text(
        "Check all parameter combinations, domain restrictions,\n"
        "missing solutions, invalid solutions, and boundary cases."
    ) is None


def test_malformed_pasted_csv_is_not_truncated() -> None:
    import pytest

    from axiara.core.errors import ValidationError
    from axiara.ingestion.quarantine import parse_csv_strict

    prompt = "Analyze this table:\n\nstation_id,obs_date,element,value,qflag\nA,2024-07-15,TMAX,325,\nB,2024-07-15,TMAX,290,,extra"
    task = interpret_user_prompt(prompt)
    assert task.csv_content is not None
    assert task.csv_content.endswith("B,2024-07-15,TMAX,290,,extra")
    with pytest.raises(ValidationError, match="Row 2"):
        parse_csv_strict(task.csv_content.encode())


def test_unterminated_csv_quote_rejected() -> None:
    import pytest

    from axiara.core.errors import ValidationError
    from axiara.ingestion.quarantine import parse_csv_strict

    with pytest.raises(ValidationError, match="Malformed CSV"):
        parse_csv_strict(b'name,value\nAlice,12\nBob,"unterminated')


def test_header_like_greeting_is_not_a_dataset() -> None:
    prompt = "Hello, Axiara\nCan you help me?"
    assert _extract_csv_from_text(prompt) is None
    assert interpret_user_prompt(prompt).kind == "clarification"


def test_unsupported_guarded_branch_does_not_get_verified() -> None:
    task = interpret_user_prompt("Verify x = a", proposed_answer="if a = a then x = a; if a < 0 then x = sqrt(a^2) + 1")
    assert task.kind == "clarification"


def test_variable_domain_not_silently_discarded() -> None:
    task = interpret_user_prompt("Verify x^2=4 for x > 0", proposed_answer="x=2")
    assert task.kind == "algebra"
    assert task.domain_constraints == ["x > 0"]
    report = verify_algebra_claim(variable=task.variable, parameters=task.parameters, predicate=task.predicate, domain_constraints=task.domain_constraints, candidate_branches=[SolutionBranch(**b) for b in task.candidate_branches])
    assert report.status == "PROVED_SCOPED"


def test_explanation_identifies_actual_zero_denominator() -> None:
    from axiara.reason.interpreter import build_human_explanation
    result = build_human_explanation(status='DISPROVED', reason_code='FAILED_SPURIOUS_SOLUTION', predicate='1/(x-1)=1/(x+1)', variable='x', denominators=['(x - 1)', '(x + 1)'], obligations=[{'status':'DISPROVED', 'obligation':'spurious_solution', 'witness':{'assignment':{'x':'-1'}, 'recheck_reason':'domain_violation_confirmed'}}])
    assert '(x + 1) = 0' in result['counterexample_text']


def test_correction_is_independently_checked() -> None:
    from axiara.reason.interpreter import build_human_explanation
    result = build_human_explanation(status='DISPROVED', reason_code='FAILED_LOST_SOLUTION', predicate='x^2 = 4', variable='x', denominators=[], obligations=[{'status':'DISPROVED','obligation':'lost_solution','witness':{'assignment':{'x':'-2'},'recheck_reason':'lost_solution_confirmed'}}])
    assert result['corrected_cases'] and '-2' in result['corrected_cases'][0]


def test_parameterized_linear_repair_is_checked() -> None:
    from axiara.reason.repair import propose_checked_repair
    result = propose_checked_repair(predicate='a*x+b=0', variable='x', parameters=['a','b'], domain_constraints=[])
    assert len(result) == 3 and 'a != 0' in result[0]


def test_general_interval_repair_is_checked() -> None:
    from axiara.reason.repair import propose_checked_repair
    result = propose_checked_repair(predicate='x^2 < 4', variable='x', parameters=[], domain_constraints=[])
    assert result and 'x > -2' in result[0] and 'x < 2' in result[0]


def test_parameterized_rational_repair_respects_actual_rhs() -> None:
    from axiara.reason.repair import propose_checked_repair
    result = propose_checked_repair(predicate='(x^2-a^2)/(x-a)=b+1', variable='x', parameters=['a','b'], domain_constraints=[])
    assert result and any('b + 1' in case for case in result)


def test_unsupported_parameterized_repair_abstains() -> None:
    from axiara.reason.repair import propose_checked_repair
    assert propose_checked_repair(predicate='x^3 + x = a', variable='x', parameters=['a'], domain_constraints=[]) == []


def test_ghcn_contract_requires_explicit_date_and_units() -> None:
    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,325,\n"
    missing_date = interpret_user_prompt("What fraction of stations exceeded 30°C?", attachment_content=csv_data)
    assert missing_date.kind == "sql_csv"
    assert missing_date.data_contract is not None
    assert not missing_date.data_contract.is_complete
    assert "date" in missing_date.data_contract.missing_fields

    missing_unit = interpret_user_prompt("What fraction of stations exceeded 30 on 2024-07-15?", attachment_content=csv_data)
    assert missing_unit.data_contract is not None
    assert not missing_unit.data_contract.is_complete
    assert any("unit" in a.lower() for a in missing_unit.data_contract.ambiguities)

    missing_thresh = interpret_user_prompt("What fraction of stations exceeded the threshold on 2024-07-15?", attachment_content=csv_data)
    assert missing_thresh.data_contract is not None
    assert not missing_thresh.data_contract.is_complete
    assert "threshold" in missing_thresh.data_contract.missing_fields


def test_ghcn_contract_preserves_exact_metric_comparison_element_and_unit() -> None:
    csv_single = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,180,\n"
    avg_task = interpret_user_prompt("What was the average temperature on 2024-07-15?", attachment_content=csv_single)
    assert avg_task.data_contract is not None
    assert avg_task.data_contract.is_complete
    assert avg_task.data_contract.metric == "avg"
    assert avg_task.data_contract.comparison is None
    assert avg_task.data_contract.threshold is None

    below_task = interpret_user_prompt("How many stations were below 20°C on 2024-07-15?", attachment_content=csv_single)
    assert below_task.data_contract is not None
    assert below_task.data_contract.is_complete
    assert below_task.data_contract.metric == "count"
    assert below_task.data_contract.comparison == "<"
    assert below_task.data_contract.threshold == 20.0
    assert below_task.data_contract.threshold_celsius == 20.0

    fahr_task = interpret_user_prompt("What fraction of stations exceeded 86°F on 2024-07-15?", attachment_content=csv_single)
    assert fahr_task.data_contract is not None
    assert fahr_task.data_contract.is_complete
    assert fahr_task.data_contract.threshold == 86.0
    assert fahr_task.data_contract.threshold_unit == "fahrenheit"
    assert fahr_task.data_contract.threshold_celsius == 30.0

    median_task = interpret_user_prompt("What was the median temperature on 2024-07-15?", attachment_content=csv_single)
    assert median_task.data_contract is not None
    assert not median_task.data_contract.is_complete
    assert any("median" in a.lower() for a in median_task.data_contract.ambiguities)

    csv_multi = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S1,2024-07-15,TMIN,150,\n"
    )
    ambig_elem = interpret_user_prompt("What was the average temperature on 2024-07-15?", attachment_content=csv_multi)
    assert ambig_elem.data_contract is not None
    assert not ambig_elem.data_contract.is_complete
    assert any("multiple elements" in a.lower() for a in ambig_elem.data_contract.ambiguities)

    explicit_tmin = interpret_user_prompt("What was the average TMIN on 2024-07-15?", attachment_content=csv_multi)
    assert explicit_tmin.data_contract is not None
    assert explicit_tmin.data_contract.is_complete
    assert explicit_tmin.data_contract.element == "TMIN"


def test_ghcn_contract_rejects_multiple_requested_elements() -> None:
    csv_multi = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,320,\n"
        "S1,2024-07-15,TMIN,150,\n"
    )
    both = interpret_user_prompt("What was the average TMAX and TMIN on 2024-07-15?", attachment_content=csv_multi)
    assert both.data_contract is not None
    assert not both.data_contract.is_complete
    assert both.data_contract.element is None
    assert any("multiple elements" in a.lower() and "TMAX" in a and "TMIN" in a for a in both.data_contract.ambiguities)

    both_lower = interpret_user_prompt("What was the average tmax and tmin on 2024-07-15?", attachment_content=csv_multi)
    assert both_lower.data_contract is not None
    assert not both_lower.data_contract.is_complete
    assert both_lower.data_contract.element is None

    csv_single = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,320,\n"
    mixed = interpret_user_prompt("What was the average TMAX and PRCP on 2024-07-15?", attachment_content=csv_single)
    assert mixed.data_contract is not None
    assert not mixed.data_contract.is_complete
    assert mixed.data_contract.element is None

    repeated = interpret_user_prompt("What was the average TMAX (compare TMAX) on 2024-07-15?", attachment_content=csv_single)
    assert repeated.data_contract is not None
    assert repeated.data_contract.is_complete
    assert repeated.data_contract.element == "TMAX"


def test_ghcn_contract_rejects_invalid_calendar_dates() -> None:
    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,325,\n"
    for bad_date in ("2024-99-99", "2024-13-01", "2024-02-30", "2023-02-29", "0000-01-01"):
        task = interpret_user_prompt(f"What fraction of stations exceeded 30°C on {bad_date}?", attachment_content=csv_data)
        assert task.data_contract is not None
        assert not task.data_contract.is_complete, f"Expected invalid date {bad_date} to be rejected"
        assert task.data_contract.target_date is None
        assert any("invalid date" in a.lower() and bad_date in a for a in task.data_contract.ambiguities)

    multi = interpret_user_prompt(
        "What fraction of stations exceeded 30°C on 2024-07-15 and 2024-99-99?",
        attachment_content=csv_data,
    )
    assert multi.data_contract is not None
    assert not multi.data_contract.is_complete
    assert any("multiple dates" in a.lower() for a in multi.data_contract.ambiguities)
    assert any("invalid date" in a.lower() and "2024-99-99" in a for a in multi.data_contract.ambiguities)

    leap = interpret_user_prompt("What fraction of stations exceeded 30°C on 2024-02-29?", attachment_content=csv_data)
    assert leap.data_contract is not None
    assert leap.data_contract.is_complete
    assert leap.data_contract.target_date == "2024-02-29"

    non_ghcn = interpret_user_prompt("Analyze on 2024-99-99", attachment_content="name,value\nAlice,12\n")
    assert non_ghcn.kind == "sql_csv"
    assert non_ghcn.target_date is None


def test_ghcn_contract_handles_negated_comparisons_fail_closed() -> None:
    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,300,\n"

    expected_inversions = [
        ("What fraction of stations were not above 30°C on 2024-07-15?", "<="),
        ("What fraction of stations did not exceed 30°C on 2024-07-15?", "<="),
        ("How many stations didn't exceed 30°C on 2024-07-15?", "<="),
        ("How many stations were not below 20°C on 2024-07-15?", ">="),
        ("How many stations were not at least 30°C on 2024-07-15?", "<"),
        ("How many stations were not at most 30°C on 2024-07-15?", ">"),
        ("How many stations did not equal 30°C on 2024-07-15?", "!="),
        ("How many stations were not > 30°C on 2024-07-15?", "<="),
        ("How many stations were not>30°C on 2024-07-15?", "<="),
        ("How many stations were not equal to 30°C on 2024-07-15?", "!="),
        ("How many stations had no less than 20°C on 2024-07-15?", ">="),
        ("How many stations were not missing and exceeded 30°C on 2024-07-15?", ">"),
    ]
    for prompt, expected_op in expected_inversions:
        task = interpret_user_prompt(prompt, attachment_content=csv_data)
        assert task.data_contract is not None
        assert task.data_contract.is_complete, f"Expected complete contract for: {prompt} ({task.data_contract.ambiguities})"
        assert task.data_contract.comparison == expected_op, f"{prompt}: expected {expected_op}, got {task.data_contract.comparison}"

    ambiguous_negations = [
        "What fraction of stations were not not equal to 30°C on 2024-07-15?",
        "What fraction of stations were not no less than 30°C on 2024-07-15?",
        "What fraction of stations were not flagged above 30°C on 2024-07-15?",
        "What fraction of stations excluding those above 30°C on 2024-07-15?",
        "What fraction of stations were not (above 30°C) on 2024-07-15?",
    ]
    for prompt in ambiguous_negations:
        task = interpret_user_prompt(prompt, attachment_content=csv_data)
        assert task.data_contract is not None
        assert not task.data_contract.is_complete, f"Expected clarification for: {prompt}"
        assert task.data_contract.comparison is None


def test_ghcn_contract_rejects_range_and_unparsed_temperature_conditions() -> None:
    csv_data = "station_id,obs_date,element,value,qflag\nS1,2024-07-15,TMAX,250,\n"
    range_prompts = [
        "How many stations were between 20°C and 30°C on 2024-07-15?",
        "How many stations were between 20 and 30 on 2024-07-15?",
        "How many stations were not between 20°C and 30°C on 2024-07-15?",
        "How many stations were outside 20°C and 30°C on 2024-07-15?",
        "How many stations were from 20°C to 30°C on 2024-07-15?",
        "How many stations were within 5°C of 25°C on 2024-07-15?",
        "How many stations were 20-30°C on 2024-07-15?",
        "How many stations had 20°C < TMAX < 30°C on 2024-07-15?",
        "How many stations recorded 30°C or higher on 2024-07-15?",
        "How many stations were equal to the threshold on 2024-07-15?",
        "How many stations were 20°C to 30°C and above 10°C on 2024-07-15?",
    ]
    for prompt in range_prompts:
        task = interpret_user_prompt(prompt, attachment_content=csv_data)
        assert task.data_contract is not None
        assert not task.data_contract.is_complete, f"Expected clarification for: {prompt}"


def test_pasted_csv_with_multiple_elements_and_dates_does_not_pollute_question() -> None:
    pasted = (
        "What was the average TMIN on 2024-07-15?\n\n"
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-14,TMAX,350,\n"
        "S1,2024-07-15,TMAX,360,\n"
        "S1,2024-07-15,TMIN,120,\n"
    )
    task = interpret_user_prompt(pasted)
    assert task.kind == "sql_csv"
    assert task.data_contract is not None
    assert task.data_contract.is_complete, task.data_contract.ambiguities
    assert task.data_contract.element == "TMIN"
    assert task.data_contract.target_date == "2024-07-15"
    assert task.data_contract.metric == "avg"

    # Question below pasted CSV also works cleanly
    pasted_below = (
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-14,TMAX,350,\n"
        "S1,2024-07-15,TMIN,120,\n\n"
        "What was the average TMIN on 2024-07-15?"
    )
    task_below = interpret_user_prompt(pasted_below)
    assert task_below.data_contract is not None
    assert task_below.data_contract.is_complete, task_below.data_contract.ambiguities
    assert task_below.data_contract.element == "TMIN"
    assert task_below.data_contract.target_date == "2024-07-15"

    # Ambiguous pasted CSV where the question itself omits element still triggers ambiguity
    pasted_ambig = (
        "What was the average temperature on 2024-07-15?\n\n"
        "station_id,obs_date,element,value,qflag\n"
        "S1,2024-07-15,TMAX,350,\n"
        "S1,2024-07-15,TMIN,120,\n"
    )
    task_ambig = interpret_user_prompt(pasted_ambig)
    assert task_ambig.data_contract is not None
    assert not task_ambig.data_contract.is_complete
    assert any("csv contains multiple elements" in a.lower() for a in task_ambig.data_contract.ambiguities)

    # Non-GHCN pasted CSV dates do not leak into target_date
    pasted_generic = "Analyze this table:\n\nname,obs_date,value\nAlice,2024-07-14,12\nBob,2024-07-15,18"
    generic = interpret_user_prompt(pasted_generic)
    assert generic.kind == "sql_csv"
    assert generic.target_date is None
