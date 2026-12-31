"""Unified intelligent Ask endpoint (`POST /v1/ask`) powering the clean Axiara workspace.

Accepts a plain-English request, proposed answer, and optional attached CSV data:
1. Interprets the request into a typed algebra or data verification task.
2. Applies Axiara Shield (`local_only` / Private mode default).
3. Creates a versioned contract, approves assumptions if unambiguous, and executes
   isolated Axiara Verify checks + Axiara Trace evidence validation.
4. Returns a calm, plain-English result with progressive-disclosure evidence, assumptions,
   and privacy decision details — while preserving full persisted run/evidence/audit lineage.
"""

from __future__ import annotations

import asyncio
from typing import Literal
from uuid import uuid4

from fastapi import APIRouter, Depends, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlglot import exp

from axiara.api.routes.conversations import (
    ensure_conversation_for_ask,
    save_conversation_turn,
)
from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.contracts.service import approve_contract, create_contract
from axiara.core.canonical import sha256_canonical
from axiara.core.errors import AuthorizationError, AxiaraError, PolicyDeniedError
from axiara.core.types import OriginKind, RunState, StrictModel
from axiara.db.models import (
    CheckRecord,
    Claim,
    Evidence,
    LineageEdge,
    PrivacyDecisionRecord,
    Run,
    Source,
)
from axiara.db.session import get_db
from axiara.ingestion.pipeline import approve_snapshot, ingest_bytes_to_snapshot
from axiara.reason.gateway import ProviderEgressGateway, issue_shield_clearance_token
from axiara.reason.interpreter import (
    build_human_explanation,
    interpret_user_prompt,
    is_valid_iso_date,
)
from axiara.shield.policy import evaluate_egress
from axiara.shield.projection import PublicChatEnvelope, PublicChatTurn
from axiara.storage.factory import create_object_store
from axiara.trace.audit import log_audit_event
from axiara.workflow.orchestrator import execute_run, load_active_policy
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events

router = APIRouter(prefix="/v1", tags=["ask"])



class ChatTurn(StrictModel):
    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=4000)


class AskRequest(StrictModel):
    prompt: str = Field(min_length=1, max_length=4000)
    proposed_answer: str | None = Field(default=None, max_length=1000)
    attachment_content: str | None = Field(default=None, max_length=2_000_000)
    attachment_name: str | None = Field(default=None, max_length=128)
    conversation_id: str | None = Field(default=None, max_length=64)
    privacy_mode: Literal["auto", "private", "typed_projection", "external_chat"] | None = None
    private_mode: bool = True
    classification: str = Field(default="public", pattern=r"^(public|internal|confidential|restricted|unclassified)$")
    history: list[ChatTurn] = Field(default_factory=list, max_length=20)


def _execute_ask(
    body: AskRequest,
    ctx: TenantContext,
    settings: Settings,
    db: Session,
) -> dict[str, object]:
    task = interpret_user_prompt(
        body.prompt,
        proposed_answer=body.proposed_answer,
        attachment_content=body.attachment_content,
    )

    if task.kind == "clarification":
        effective_private = body.private_mode if body.privacy_mode is None else (body.privacy_mode == "private")
        if not effective_private and settings.deepseek_configured:
            policy = load_active_policy(db, ctx.tenant_id)
            envelope = PublicChatEnvelope(
                policy_version=policy.version,
                history=[PublicChatTurn(role=h.role, content=h.content) for h in body.history],
                prompt=body.prompt,
            )
            verdict = evaluate_egress(
                policy=policy,
                classification=body.classification,
                local_only_requested=False,
                envelope=envelope,
            )
            if not verdict.egress_allowed:
                return {
                    "outcome": "chat",
                    "headline": "",
                    "summary": "Axiara Shield kept this conversation local. Check the workspace privacy policy or remove sensitive content.",
                    "private_mode": True,
                    "privacy": {
                        "decision": verdict.decision.value,
                        "egress_allowed": False,
                        "policy_version": verdict.policy_version,
                        "reason_codes": list(verdict.reason_codes),
                    },
                }

            assert verdict.payload_sha256 is not None
            clearance = issue_shield_clearance_token(
                secret=settings.gateway_shared_secret, policy_version=policy.version,
                classification=body.classification, payload_sha256=verdict.payload_sha256,
            )
            gateway = ProviderEgressGateway(settings)
            try:
                reply = asyncio.run(gateway.forward_chat(
                    raw_envelope=envelope.model_dump(mode="json"),
                    shared_secret=settings.gateway_shared_secret,
                    clearance_token=clearance,
                    rate_key=f"tenant:{ctx.tenant_id}",
                ))
            except (AuthorizationError, PolicyDeniedError) as exc:
                return {
                    "outcome": "chat", "headline": "",
                    "summary": "Axiara Shield blocked external processing.",
                    "private_mode": True,
                    "privacy": {
                        "decision": "GATEWAY_DENIED", "egress_allowed": False,
                        "policy_version": policy.version, "reason_codes": [exc.reason_code],
                    },
                }
            except AxiaraError as exc:
                log_audit_event(
                    db, tenant_id=ctx.tenant_id, actor_id=ctx.principal.user_id,
                    action="ask.chat_failed", resource_type="reason", resource_id="deepseek",
                    correlation_id=ctx.correlation_id,
                    metadata={"reason_code": exc.reason_code, "local_only": False},
                )
                db.commit()
                return {
                    "outcome": "chat",
                    "headline": "",
                    "summary": f"Axiara Reason did not return a reply ({exc.reason_code}). You can still verify equations or CSV files locally.",
                    "private_mode": False,
                    "privacy": {
                        "decision": "ALLOW_PUBLIC_CHAT_PROVIDER_FAILED",
                        "egress_allowed": True,
                        "policy_version": verdict.policy_version,
                        "reason_codes": [*verdict.reason_codes, exc.reason_code],
                    },
                }

            log_audit_event(
                db,
                tenant_id=ctx.tenant_id,
                actor_id=ctx.principal.user_id,
                action="ask.chat",
                resource_type="reason",
                resource_id=reply.model,
                correlation_id=ctx.correlation_id,
                metadata={"model": reply.model, "tokens_used": reply.tokens_used, "local_only": False},
            )
            db.commit()
            return {
                "outcome": "chat",
                "headline": "",
                "summary": reply.content,
                "model": reply.model,
                "private_mode": False,
                "privacy": {
                    "decision": "ALLOW_PUBLIC_CHAT",
                    "egress_allowed": True,
                    "policy_version": verdict.policy_version,
                    "reason_codes": list(verdict.reason_codes),
                },
            }

        return {
            "outcome": "needs_clarification",
            "headline": task.title,
            "summary": task.clarification_question,
            "suggestions": task.suggestions,
        }

    store = create_object_store(settings)
    idem_key = f"ask-{uuid4().hex}"

    if task.kind == "algebra":
        spec: dict[str, object] = {
            "adapter": "algebra",
            "variable": task.variable,
            "parameters": task.parameters,
            "predicate": task.predicate,
            "domain_constraints": task.domain_constraints,
            "candidate_branches": task.candidate_branches,
            "assumptions": task.assumptions,
        }
        contract = create_contract(
            db,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.principal.user_id,
            title=task.title,
            adapter="algebra",
            spec_raw=spec,
            classification=body.classification,
            proposed_by="user",
        )
        # Auto-approve extracted assumptions for the interactive Ask flow so users aren't blocked by plumbing
        approve_contract(
            db,
            contract_id=contract.id,
            actor_id=ctx.principal.user_id,
            decision="approved",
            tenant_id=ctx.tenant_id,
        )
        run = Run(
            tenant_id=ctx.tenant_id,
            contract_id=contract.id,
            input_hash=contract.spec_hash,
            idempotency_key=idem_key,
            request_hash=sha256_canonical({"ask": body.prompt, "contract": contract.spec_hash}),
            state=RunState.QUEUED.value,
            result_status="PENDING",
            local_only=body.private_mode if body.privacy_mode is None else (body.privacy_mode == "private"),
            max_repair_cycles=settings.max_repair_cycles,
            created_by=ctx.principal.user_id,
        )
        db.add(run)
        db.flush()
        enqueue_outbox_event(
            db,
            tenant_id=ctx.tenant_id,
            run_id=run.id,
            event_type="run.queued",
            safe_payload={"state": RunState.QUEUED.value, "adapter": "algebra"},
        )
        relay_outbox_events(db, tenant_id=ctx.tenant_id, run_id=run.id)
        log_audit_event(
            db,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.principal.user_id,
            action="ask.submitted",
            resource_type="run",
            resource_id=str(run.id),
            correlation_id=ctx.correlation_id,
            metadata={"adapter": "algebra", "local_only": body.private_mode},
        )
        execute_run(db, settings=settings, store=store, run_id=run.id)
        db.flush()
        db.refresh(run)

        claim = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == run.id)).scalar_one_or_none()
        checks = (
            db.execute(select(CheckRecord).where(CheckRecord.tenant_id == ctx.tenant_id, CheckRecord.claim_id == claim.id)).scalars().all()
            if claim
            else []
        )
        ev = (
            db.execute(select(Evidence).where(Evidence.tenant_id == ctx.tenant_id, Evidence.claim_id == claim.id)).scalars().first()
            if claim
            else None
        )
        priv = (
            db.execute(
                select(PrivacyDecisionRecord)
                .where(PrivacyDecisionRecord.tenant_id == ctx.tenant_id, PrivacyDecisionRecord.run_id == run.id)
                .order_by(PrivacyDecisionRecord.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        )
        lineage = (
            db.execute(
                select(LineageEdge).where(
                    LineageEdge.tenant_id == ctx.tenant_id,
                    (LineageEdge.child_id == claim.id) | (LineageEdge.parent_id == claim.id),
                )
            ).scalars().all()
            if claim
            else []
        )

        obligations_out = [
            {
                "obligation": chk.obligation,
                "status": chk.status,
                "reason_code": chk.reason_code,
                "duration_ms": chk.duration_ms,
                "witness": (chk.details_json or {}).get("witness"),
            }
            for chk in checks
        ]
        explanation = build_human_explanation(
            status=run.result_status,
            reason_code=claim.reason_code if claim else run.result_status,
            predicate=task.predicate,
            variable=task.variable,
            denominators=list((run.summary_json or {}).get("denominators", [])),
            obligations=obligations_out,
            domain_constraints=task.domain_constraints,
            parameters=task.parameters,
        )

        response: dict[str, object] = {
            "outcome": "verified",
            "run_id": str(run.id),
            "contract_id": str(contract.id),
            "adapter": "algebra",
            "status": run.result_status,
            "state": run.state,
            "private_mode": run.local_only,
            "predicate": task.predicate,
            "variable": task.variable,
            "parameters": task.parameters,
            "headline": explanation["headline"],
            "summary": explanation["summary"],
            "counterexample_text": explanation["counterexample_text"],
            "counterexample_assignment": explanation["counterexample_assignment"],
            "corrected_cases": explanation["corrected_cases"],
            "assumptions": task.assumptions,
            "evidence": {
                "checker_version": claim.checker_version if claim else None,
                "content_hash": ev.content_hash if ev else None,
                "manifest_signature": ev.manifest_signature if ev else None,
                "obligations": obligations_out,
                "lineage": [
                    {
                        "parent_kind": e.parent_kind,
                        "parent_id": str(e.parent_id),
                        "relation": e.relation,
                        "child_kind": e.child_kind,
                        "child_id": str(e.child_id),
                    }
                    for e in lineage
                ],
            },
            "privacy": {
                "decision": priv.decision if priv else "LOCAL_ONLY",
                "egress_allowed": priv.egress_allowed if priv else False,
                "policy_version": priv.policy_version if priv else 1,
                "reason_codes": list(priv.reason_codes) if priv else ["LOCAL_ONLY_REQUESTED"],
            },
        }
        db.commit()
        return response

    # SQL / CSV attachment flow
    if not task.csv_content:
        return {
            "outcome": "needs_clarification",
            "headline": "Attach a CSV file to analyze",
            "summary": "I detected a data question. Attach or paste a CSV table so I can check it against an independent calculation.",
            "suggestions": ["Verify (x² − a²)/(x − a) = b with answer x = b − a"],
        }

    # Ensure a workspace source exists for uploaded CSV datasets (race-safe via savepoint)
    src = db.execute(
        select(Source).where(Source.tenant_id == ctx.tenant_id, Source.slug == "ask-uploads")
    ).scalar_one_or_none()
    if src is None:
        candidate_src = Source(
            tenant_id=ctx.tenant_id,
            slug="ask-uploads",
            name="Uploaded Documents",
            connector_id="noaa_ghcn_daily" if "station_id" in task.csv_content.splitlines()[0] else "tabular_csv",
            trust_state="pending",
            origin_kind=OriginKind.PRODUCTION.value if settings.is_production else OriginKind.TEST_SYNTHETIC.value,
            owner=ctx.principal.user_id,
            license="user-provided",
            access_scope=body.classification,
        )
        try:
            with db.begin_nested():
                db.add(candidate_src)
                db.flush()
            src = candidate_src
        except IntegrityError:
            src = db.execute(
                select(Source).where(Source.tenant_id == ctx.tenant_id, Source.slug == "ask-uploads")
            ).scalar_one()

    snap = ingest_bytes_to_snapshot(
        db,
        settings=settings,
        store=store,
        tenant_id=ctx.tenant_id,
        source=src,
        raw_bytes=task.csv_content.encode("utf-8"),
        format_kind="csv",
        origin_kind=src.origin_kind,
    )
    approve_snapshot(
        db,
        snapshot_id=snap.id,
        actor_id=ctx.principal.user_id,
        decision="approved",
        tenant_id=ctx.tenant_id,
    )
    header = task.csv_content.splitlines()[0]
    is_ghcn = "station_id" in header and "obs_date" in header and "element" in header and "value" in header
    if is_ghcn:
        import math
        import re

        dc = task.data_contract
        if dc is None or not dc.is_complete:
            db.commit()
            return {
                "outcome": "needs_clarification",
                "headline": task.title or "Clarify your data question before verification",
                "summary": task.clarification_question
                or "Please specify the exact metric, comparison, threshold, units, element, and date before running verification.",
                "suggestions": task.suggestions,
                "data_contract": dc.to_dict() if dc else None,
            }

        assert dc.metric is not None and dc.target_date is not None and dc.element is not None
        if not is_valid_iso_date(dc.target_date):
            db.commit()
            return {
                "outcome": "needs_clarification",
                "headline": "Clarify target date",
                "summary": f"Target date `{dc.target_date}` must be a valid calendar date in YYYY-MM-DD format.",
                "suggestions": task.suggestions,
                "data_contract": dc.to_dict(),
            }
        if not re.fullmatch(r"[A-Z0-9_]{1,16}", dc.element):
            db.commit()
            return {
                "outcome": "needs_clarification",
                "headline": "Clarify element code",
                "summary": f"Element `{dc.element}` is not a valid GHCN element identifier.",
                "suggestions": task.suggestions,
                "data_contract": dc.to_dict(),
            }

        t_date = dc.target_date
        elem = dc.element
        metric = dc.metric
        comparison = dc.comparison
        thresh_c = dc.threshold_celsius
        if thresh_c is not None and not math.isfinite(thresh_c):
            db.commit()
            return {
                "outcome": "needs_clarification",
                "headline": "Clarify threshold",
                "summary": "Threshold must be a finite numeric value.",
                "suggestions": task.suggestions,
                "data_contract": dc.to_dict(),
            }

        op_cls_map: dict[str, type[exp.Binary]] = {
            ">": exp.GT,
            ">=": exp.GTE,
            "<": exp.LT,
            "<=": exp.LTE,
            "=": exp.EQ,
            "!=": exp.NEQ,
        }
        if comparison is not None and comparison not in op_cls_map:
            db.commit()
            return {
                "outcome": "needs_clarification",
                "headline": "Clarify comparison operator",
                "summary": f"Comparison `{comparison}` is not supported.",
                "suggestions": task.suggestions,
                "data_contract": dc.to_dict(),
            }

        # Build AST query with SQLGlot expressions (zero string interpolation into SQL!)
        value_col = exp.column("value")
        resolved_cte = (
            exp.select(
                exp.column("station_id"),
                exp.alias_(exp.Min(this=value_col.copy()), "value"),
            )
            .from_(exp.to_table("observations"))
            .where(
                exp.and_(
                    exp.EQ(this=exp.column("element"), expression=exp.Literal.string(elem)),
                    exp.EQ(this=exp.column("obs_date"), expression=exp.Literal.string(t_date)),
                    exp.Not(this=exp.Is(this=value_col.copy(), expression=exp.Null())),
                    exp.EQ(
                        this=exp.Coalesce(expressions=[exp.column("qflag"), exp.Literal.string("")]),
                        expression=exp.Literal.string(""),
                    ),
                )
            )
            .group_by(exp.column("station_id"))
            .having(exp.EQ(this=exp.Min(this=value_col.copy()), expression=exp.Max(this=value_col.copy())))
        )
        scale = 10.0 if dc.value_unit == "tenths_c" else 1.0
        cond_expr: exp.Binary | None = None
        if comparison is not None and thresh_c is not None:
            thresh_raw = round(thresh_c * scale, 4)
            cond_expr = op_cls_map[comparison](
                this=value_col.copy(),
                expression=exp.Literal.number(thresh_raw),
            )

        metric_expr: exp.Expression
        if metric == "fraction":
            if cond_expr is None:
                db.commit()
                return {
                    "outcome": "needs_clarification",
                    "headline": "Clarify comparison and threshold",
                    "summary": "Fraction queries require an explicit comparison operator, numeric threshold, and unit.",
                    "suggestions": task.suggestions,
                    "data_contract": dc.to_dict(),
                }
            hit_sum = exp.Sum(
                this=exp.Case(
                    ifs=[exp.If(this=cond_expr, true=exp.Literal.number(1))],
                    default=exp.Literal.number(0),
                )
            )
            metric_expr = exp.Div(
                this=exp.Cast(this=hit_sum, to=exp.DataType.build("DOUBLE")),
                expression=exp.Nullif(this=exp.Count(this=value_col.copy()), expression=exp.Literal.number(0)),
            )
            main_select = exp.select(exp.alias_(metric_expr, "metric_val")).from_(exp.to_table("resolved"))
        elif metric == "count":
            if cond_expr is not None:
                hit_sum = exp.Sum(
                    this=exp.Case(
                        ifs=[exp.If(this=cond_expr, true=exp.Literal.number(1))],
                        default=exp.Literal.number(0),
                    )
                )
                metric_expr = exp.Coalesce(expressions=[hit_sum, exp.Literal.number(0)])
            else:
                metric_expr = exp.Count(this=value_col.copy())
            main_select = exp.select(exp.alias_(metric_expr, "metric_val")).from_(exp.to_table("resolved"))
        else:
            agg_cls_map: dict[str, type[exp.AggFunc]] = {
                "avg": exp.Avg,
                "sum": exp.Sum,
                "min": exp.Min,
                "max": exp.Max,
            }
            scaled_val = exp.Div(this=value_col.copy(), expression=exp.Literal.number(scale))
            main_select = exp.select(
                exp.alias_(agg_cls_map[metric](this=scaled_val), "metric_val")
            ).from_(exp.to_table("resolved"))
            if cond_expr is not None:
                main_select = main_select.where(cond_expr)

        candidate_sql = main_select.with_("resolved", as_=resolved_cte).sql(dialect="duckdb")

        sql_spec: dict[str, object] = {
            "adapter": "sql",
            "snapshot_id": str(snap.id),
            "table_name": "observations",
            "columns": [
                {"name": "station_id", "duckdb_type": "VARCHAR"},
                {"name": "obs_date", "duckdb_type": "VARCHAR"},
                {"name": "element", "duckdb_type": "VARCHAR"},
                {"name": "value", "duckdb_type": "DOUBLE"},
                {"name": "qflag", "duckdb_type": "VARCHAR"},
            ],
            "candidate_sql": candidate_sql,
            "oracle_kind": "ghcn_contract",
            "result_column": "metric_val",
            "units": "tenths_celsius" if dc.value_unit == "tenths_c" else "celsius",
            "value_unit": dc.value_unit,
            "target_date": t_date,
            "element": elem,
            "metric": metric,
            "comparison": comparison,
            "threshold_celsius": thresh_c,
            "threshold_input": dc.threshold,
            "threshold_input_unit": dc.threshold_unit,
            "accepted_qflags": dc.accepted_qflags,
            "duplicate_policy": dc.duplicate_policy,
            "null_policy": dc.null_policy,
        }
        contract = create_contract(
            db,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.principal.user_id,
            title=f"Data check ({metric} {elem} {t_date})",
            adapter="sql",
            spec_raw=sql_spec,
            classification=body.classification,
            proposed_by="user",
        )
        approve_contract(db, contract_id=contract.id, actor_id=ctx.principal.user_id, decision="approved", tenant_id=ctx.tenant_id)
        run = Run(
            tenant_id=ctx.tenant_id,
            contract_id=contract.id,
            input_hash=contract.spec_hash,
            idempotency_key=idem_key,
            request_hash=sha256_canonical({"ask": body.prompt, "snap": str(snap.id), "contract": contract.spec_hash}),
            state=RunState.QUEUED.value,
            result_status="PENDING",
            local_only=body.private_mode if body.privacy_mode is None else (body.privacy_mode == "private"),
            max_repair_cycles=settings.max_repair_cycles,
            created_by=ctx.principal.user_id,
        )
        db.add(run)
        db.flush()
        execute_run(db, settings=settings, store=store, run_id=run.id)
        db.flush()
        db.refresh(run)
        claim = db.execute(select(Claim).where(Claim.tenant_id == ctx.tenant_id, Claim.run_id == run.id)).scalar_one_or_none()
        ev = (
            db.execute(select(Evidence).where(Evidence.tenant_id == ctx.tenant_id, Evidence.claim_id == claim.id)).scalars().first()
            if claim
            else None
        )
        priv_sql = (
            db.execute(
                select(PrivacyDecisionRecord)
                .where(PrivacyDecisionRecord.tenant_id == ctx.tenant_id, PrivacyDecisionRecord.run_id == run.id)
                .order_by(PrivacyDecisionRecord.created_at.desc())
                .limit(1)
            ).scalar_one_or_none()
        )
        oracle_out = (ev.payload_json or {}).get("oracle_result", {}) if ev else {}
        val = oracle_out.get("result_value")

        comp_phrase_map = {
            ">": "exceeded",
            ">=": "were at least",
            "<": "were below",
            "<=": "were at most",
            "=": "equaled",
            "!=": "did not equal",
        }
        thresh_label = ""
        if comparison is not None and thresh_c is not None:
            comp_phrase = comp_phrase_map[comparison]
            if dc.threshold_unit == "fahrenheit" and dc.threshold is not None:
                thresh_label = f"{comp_phrase} {dc.threshold:g}°F ({thresh_c:g}°C)"
            else:
                thresh_label = f"{comp_phrase} {thresh_c:g}°C"

        if run.result_status == "TESTED_SNAPSHOT":
            if val is None:
                headline = f"Checked your dataset: undefined (no qualifying {elem} stations on {t_date})."
            elif metric == "fraction" and isinstance(val, (int, float)):
                headline = f"Checked your dataset: {val * 100:.1f}% of valid {elem} stations {thresh_label} on {t_date}."
            elif metric == "count" and isinstance(val, (int, float)):
                scope_part = f" {thresh_label}" if thresh_label else ""
                headline = f"Checked your dataset: {round(val)} valid {elem} station(s){scope_part} on {t_date}."
            elif isinstance(val, (int, float)):
                label_map = {"avg": "average", "sum": "sum", "min": "minimum", "max": "maximum"}
                scope_part = f" ({thresh_label})" if thresh_label else ""
                headline = f"Checked your dataset: {label_map[metric]} {elem}{scope_part} on {t_date} is {val:.2f}°C."
            else:
                headline = f"Checked your dataset for {metric} {elem} on {t_date}."
        else:
            headline = "We found an issue while checking your dataset."

        assumptions = [
            f"Metric: {metric}",
            f"Element: {elem}",
            f"Date filter: {t_date}",
            f"Source value unit: {'tenths of °C (divided by 10)' if dc.value_unit == 'tenths_c' else '°C'}",
            "Missing values, quality-flagged rows, and conflicting duplicate station observations excluded explicitly.",
        ]
        if comparison is not None and thresh_c is not None:
            if dc.threshold_unit == "fahrenheit" and dc.threshold is not None:
                assumptions.append(f"Condition: {comparison} {dc.threshold:g}°F (converted to {thresh_c:g}°C)")
            else:
                assumptions.append(f"Condition: {comparison} {thresh_c:g}°C")
        else:
            assumptions.append("Condition: none (all valid station values included)")

        out: dict[str, object] = {
            "outcome": "verified",
            "run_id": str(run.id),
            "contract_id": str(contract.id),
            "adapter": "sql",
            "status": run.result_status,
            "state": run.state,
            "private_mode": run.local_only,
            "headline": headline,
            "summary": (
                "Ran in a locked-down sandbox and cross-checked against an independent calculation. "
                f"Metric: {metric} · Element: {elem} · Rows: {snap.row_count} · "
                f"Excluded missing: {oracle_out.get('excluded_missing', 0)} · "
                f"Excluded flagged: {oracle_out.get('excluded_quality_flag', 0)} · "
                f"Excluded duplicate: {oracle_out.get('excluded_duplicate', 0)}."
            ),
            "counterexample_text": None,
            "counterexample_assignment": None,
            "corrected_cases": [],
            "data_contract": dc.to_dict(),
            "assumptions": assumptions,
            "evidence": {
                "checker_version": claim.checker_version if claim else None,
                "content_hash": ev.content_hash if ev else None,
                "manifest_signature": ev.manifest_signature if ev else None,
                "snapshot_sha256": snap.sha256,
                "oracle_result": oracle_out,
                "obligations": [],
                "lineage": [],
            },
            "privacy": {
                "decision": priv_sql.decision if priv_sql else "LOCAL_ONLY",
                "egress_allowed": priv_sql.egress_allowed if priv_sql else False,
                "policy_version": priv_sql.policy_version if priv_sql else 1,
                "reason_codes": list(priv_sql.reason_codes) if priv_sql else ["LOCAL_ONLY_REQUESTED"],
            },
        }
        db.commit()
        return out

    db.commit()
    return {
        "outcome": "needs_clarification",
        "headline": f"Uploaded {snap.row_count} rows — tell me what to check",
        "summary": (
            "Your CSV passed quarantine validation cleanly. "
            "For custom column schemas, open Advanced Verification in Settings to specify the exact metric."
        ),
        "suggestions": ["Verify (x² − a²)/(x − a) = b with answer x = b − a"],
    }


@router.post("/ask", status_code=status.HTTP_200_OK)
def ask_axiara(
    body: AskRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    conv, created = ensure_conversation_for_ask(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.principal.user_id,
        requested_id=body.conversation_id,
        prompt=body.prompt,
    )
    conv_id = conv.id
    conv_title = conv.title
    response = _execute_ask(body, ctx, settings, db)
    return save_conversation_turn(
        db,
        tenant_id=ctx.tenant_id,
        user_id=ctx.principal.user_id,
        conversation_id=conv_id,
        conversation_title=conv_title,
        created=created,
        actor_id=ctx.principal.user_id,
        correlation_id=ctx.correlation_id,
        prompt=body.prompt.strip(),
        attachment_name=body.attachment_name,
        response_body=response,
    )
