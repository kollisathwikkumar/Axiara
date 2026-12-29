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

from uuid import uuid4

from fastapi import APIRouter, Depends, status
from pydantic import Field
from sqlalchemy import select
from sqlalchemy.orm import Session

from axiara.auth.dependencies import TenantContext, get_tenant_context
from axiara.auth.policy import Permission, require_permission
from axiara.config import Settings, get_settings
from axiara.contracts.service import approve_contract, create_contract
from axiara.core.canonical import sha256_canonical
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
from axiara.reason.interpreter import build_human_explanation, interpret_user_prompt
from axiara.storage.object_store import LocalObjectStore
from axiara.trace.audit import log_audit_event
from axiara.workflow.orchestrator import execute_run
from axiara.workflow.outbox import enqueue_outbox_event, relay_outbox_events

router = APIRouter(prefix="/v1", tags=["ask"])


class AskRequest(StrictModel):
    prompt: str = Field(min_length=1, max_length=4000)
    proposed_answer: str | None = Field(default=None, max_length=1000)
    attachment_content: str | None = Field(default=None, max_length=2_000_000)
    attachment_name: str | None = Field(default=None, max_length=128)
    private_mode: bool = True
    classification: str = Field(default="public", pattern=r"^(public|internal|confidential|restricted|unclassified)$")


@router.post("/ask", status_code=status.HTTP_200_OK)
def ask_axiara(
    body: AskRequest,
    ctx: TenantContext = Depends(get_tenant_context),
    settings: Settings = Depends(get_settings),
    db: Session = Depends(get_db),
) -> dict[str, object]:
    require_permission(ctx.role, Permission.RUN_CREATE)
    task = interpret_user_prompt(
        body.prompt,
        proposed_answer=body.proposed_answer,
        attachment_content=body.attachment_content,
    )

    if task.kind == "clarification":
        return {
            "outcome": "needs_clarification",
            "headline": task.title,
            "summary": task.clarification_question,
            "suggestions": task.suggestions,
        }

    store = LocalObjectStore(settings.object_store_dir)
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
            local_only=body.private_mode,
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

    # Ensure a workspace source exists for uploaded CSV datasets
    src = db.execute(
        select(Source).where(Source.tenant_id == ctx.tenant_id, Source.slug == "ask-uploads")
    ).scalar_one_or_none()
    if src is None:
        src = Source(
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
        db.add(src)
        db.flush()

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
    is_ghcn = "station_id" in task.csv_content.splitlines()[0] and "TMAX" in task.csv_content
    if is_ghcn:
        import math
        import re

        t_date = task.target_date if (task.target_date and re.fullmatch(r"\d{4}-\d{2}-\d{2}", task.target_date)) else "2024-07-15"
        thresh_c = float(task.threshold_celsius) if math.isfinite(task.threshold_celsius) else 30.0
        thresh_raw = round(thresh_c * 10.0, 4)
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
            "candidate_sql": (
                f"SELECT CAST(SUM(CASE WHEN value > {thresh_raw} THEN 1 ELSE 0 END) AS DOUBLE) "  # noqa: S608
                f"/ NULLIF(COUNT(value), 0) AS frac FROM observations "
                f"WHERE element = 'TMAX' AND obs_date = '{t_date}' "
                "AND value IS NOT NULL AND COALESCE(qflag, '') = ''"
            ),
            "oracle_kind": "ghcn_fraction_exceeding",
            "result_column": "frac",
            "units": "tenths_celsius",
            "target_date": t_date,
            "threshold_celsius": task.threshold_celsius,
            "accepted_qflags": [""],
        }
        contract = create_contract(
            db,
            tenant_id=ctx.tenant_id,
            actor_id=ctx.principal.user_id,
            title=f"Data check ({t_date})",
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
            request_hash=sha256_canonical({"ask": body.prompt, "snap": str(snap.id)}),
            state=RunState.QUEUED.value,
            result_status="PENDING",
            local_only=body.private_mode,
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
        oracle_out = (ev.payload_json or {}).get("oracle_result", {}) if ev else {}
        val = oracle_out.get("result_value")
        pct = f"{val * 100:.1f}%" if isinstance(val, (int, float)) else "undefined (no qualifying stations)"
        headline = (
            f"Checked your dataset: {pct} of valid stations exceeded {task.threshold_celsius:g}°C on {t_date}."
            if run.result_status == "TESTED_SNAPSHOT"
            else "We found an issue while checking your dataset."
        )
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
                f"Rows: {snap.row_count} · Excluded missing: {oracle_out.get('excluded_missing', 0)} · "
                f"Excluded flagged: {oracle_out.get('excluded_quality_flag', 0)}."
            ),
            "counterexample_text": None,
            "counterexample_assignment": None,
            "corrected_cases": [],
            "assumptions": [
                f"Date filter: {t_date}",
                f"Threshold: > {task.threshold_celsius:g}°C (tenths of °C converted)",
                "Missing values and quality-flagged rows excluded explicitly.",
            ],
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
                "decision": "LOCAL_ONLY" if body.private_mode else "DENIED",
                "egress_allowed": False,
                "policy_version": 1,
                "reason_codes": ["LOCAL_ONLY_REQUESTED"] if body.private_mode else ["DEFAULT_DENY"],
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
