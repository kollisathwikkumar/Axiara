"""Deterministic local-only fallback for Axiara Reason when DeepSeek is absent or denied."""

from __future__ import annotations

from axiara.reason.schemas import AlgebraInterpretProposal, CriticProposal


def local_interpret_algebra(
    *,
    variable: str,
    parameters: list[str],
    denominators: list[str],
    has_missing_domain: bool,
) -> AlgebraInterpretProposal:
    ambiguities: list[str] = []
    if has_missing_domain:
        ambiguities.append("parameter_domain_unspecified")
    constraints = [f"{d} != 0" for d in denominators]
    return AlgebraInterpretProposal(
        variable=variable,
        parameters=parameters,
        domain_constraints=constraints,
        ambiguities=ambiguities,
    )


def local_critic_flags(
    *,
    adapter: str,
    has_denominators: bool = False,
    has_null_values: bool = False,
    has_duplicate_keys: bool = False,
    has_boundary_dates: bool = False,
) -> CriticProposal:
    edge_cases: list[str] = []
    flags: list[str] = []
    if adapter == "algebra" and has_denominators:
        edge_cases.append("denominator_zero_singularity")
        flags.append("check_definedness_exclusions")
    if adapter == "sql":
        if has_null_values:
            edge_cases.append("null_denominator_or_filter")
            flags.append("verify_null_semantics")
        if has_duplicate_keys:
            edge_cases.append("duplicate_entity_keys")
            flags.append("verify_deduplication_rule")
        if has_boundary_dates:
            edge_cases.append("time_window_boundary")
            flags.append("verify_inclusive_exclusive_bounds")
    return CriticProposal(suspected_edge_cases=edge_cases, risk_flags=flags)
