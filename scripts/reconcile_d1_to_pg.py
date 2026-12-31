"""Audited D1 -> PostgreSQL reconciliation tool (dry-run by default; never mutates live D1).

Reads a JSON export of Cloudflare D1 tables (`workspaces`, `memberships`, `privacy_policies`,
`conversations`, `conversation_messages`, `verification_runs`) and reconciles IDs, memberships,
policies, conversations, and read-only legacy run references into PostgreSQL inside explicit
RLS-scoped transactions. Legacy D1 runs are tagged `origin_authority='edge_d1_legacy'` so they
are never confused with native Python-verified runs.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from uuid import UUID

from sqlalchemy import select, text
from sqlalchemy.orm import Session

from axiara.core.canonical import sha256_canonical
from axiara.db.models import (
    Contract,
    Conversation,
    ConversationMessage,
    Membership,
    PrivacyPolicy,
    Run,
    Workspace,
)
from axiara.db.rls import set_actor_only_context, set_tenant_context
from axiara.db.session import session_scope


def reconcile_export(db: Session, export: dict[str, Any], *, apply: bool = False) -> dict[str, Any]:
    counts: dict[str, int] = {
        "workspaces_seen": 0,
        "workspaces_inserted": 0,
        "memberships_seen": 0,
        "memberships_inserted": 0,
        "policies_seen": 0,
        "policies_inserted": 0,
        "conversations_seen": 0,
        "conversations_inserted": 0,
        "messages_seen": 0,
        "messages_inserted": 0,
        "legacy_runs_seen": 0,
        "legacy_runs_inserted": 0,
        "conflicts": 0,
    }
    conflicts: list[dict[str, str]] = []

    for ws in export.get("workspaces", []):
        counts["workspaces_seen"] += 1
        ws_id = UUID(str(ws["id"]))
        actor = str(ws.get("created_by") or "migration")
        set_actor_only_context(db, actor)
        set_tenant_context(db, ws_id, actor)
        existing = db.get(Workspace, ws_id)
        if existing is not None:
            if existing.slug != ws["slug"]:
                counts["conflicts"] += 1
                conflicts.append({"kind": "workspace_slug", "id": str(ws_id)})
            continue
        counts["workspaces_inserted"] += 1
        if apply:
            db.add(
                Workspace(
                    id=ws_id,
                    slug=str(ws["slug"]),
                    name=str(ws["name"]),
                    created_by=actor,
                )
            )
            db.flush()

    for m in export.get("memberships", []):
        counts["memberships_seen"] += 1
        tid = UUID(str(m["tenant_id"]))
        uid = str(m["user_id"])
        set_tenant_context(db, tid, "migration")
        existing_m = db.execute(
            select(Membership).where(Membership.tenant_id == tid, Membership.user_id == uid)
        ).scalar_one_or_none()
        if existing_m is not None:
            if existing_m.role != m["role"]:
                counts["conflicts"] += 1
                conflicts.append({"kind": "membership_role", "tenant_id": str(tid), "user_id": uid})
            continue
        counts["memberships_inserted"] += 1
        if apply:
            db.add(Membership(tenant_id=tid, user_id=uid, email=m.get("email"), role=str(m["role"])))
            db.flush()

    for p in export.get("privacy_policies", []):
        counts["policies_seen"] += 1
        tid = UUID(str(p["tenant_id"]))
        ver = int(p["version"])
        set_tenant_context(db, tid, "migration")
        existing_p = db.execute(
            select(PrivacyPolicy).where(PrivacyPolicy.tenant_id == tid, PrivacyPolicy.version == ver)
        ).scalar_one_or_none()
        if existing_p is not None:
            continue
        counts["policies_inserted"] += 1
        if apply:
            allowed = p.get("allowed_classifications")
            if isinstance(allowed, str):
                allowed = json.loads(allowed)
            db.add(
                PrivacyPolicy(
                    tenant_id=tid,
                    version=ver,
                    allow_external_inference=bool(p.get("allow_external_inference")),
                    allow_public_chat=bool(p.get("allow_public_chat")),
                    allowed_classifications=list(allowed or ["public"]),
                    allow_exact_math_coefficients=bool(p.get("allow_exact_math_coefficients")),
                    allow_abstract_sql_schema=bool(p.get("allow_abstract_sql_schema")),
                    retention_days=int(p.get("retention_days") or 365),
                    updated_by=str(p.get("updated_by") or "migration"),
                )
            )
            db.flush()

    for c in export.get("conversations", []):
        counts["conversations_seen"] += 1
        tid = UUID(str(c["tenant_id"]))
        cid = UUID(str(c["id"]))
        set_tenant_context(db, tid, "migration")
        if db.get(Conversation, cid) is not None:
            continue
        counts["conversations_inserted"] += 1
        if apply:
            db.add(
                Conversation(
                    id=cid,
                    tenant_id=tid,
                    user_id=str(c["user_id"]),
                    title=str(c["title"])[:120],
                )
            )
            db.flush()

    for msg in export.get("conversation_messages", []):
        counts["messages_seen"] += 1
        tid = UUID(str(msg["tenant_id"]))
        mid = UUID(str(msg["id"]))
        set_tenant_context(db, tid, "migration")
        if db.get(ConversationMessage, mid) is not None:
            continue
        counts["messages_inserted"] += 1
        if apply:
            resp = msg.get("response_json")
            if isinstance(resp, str):
                resp = json.loads(resp)
            resp = dict(resp or {})
            resp.setdefault("origin_authority", "edge_d1_legacy")
            resp.setdefault("read_only_legacy", True)
            raw_run_id = msg.get("run_id")
            db.add(
                ConversationMessage(
                    id=mid,
                    tenant_id=tid,
                    conversation_id=UUID(str(msg["conversation_id"])),
                    seq=int(msg["seq"]),
                    prompt=str(msg["prompt"]),
                    attachment_name=msg.get("attachment_name"),
                    run_id=UUID(str(raw_run_id)) if raw_run_id else None,
                    response_json=resp,
                )
            )
            db.flush()

    for r in export.get("verification_runs", []):
        counts["legacy_runs_seen"] += 1
        tid = UUID(str(r["tenant_id"]))
        rid = UUID(str(r["id"]))
        cid = UUID(str(r["contract_id"]))
        set_tenant_context(db, tid, "migration")
        if db.get(Run, rid) is not None:
            continue
        counts["legacy_runs_inserted"] += 1
        if apply:
            if db.get(Contract, cid) is None:
                spec = {"legacy_import": True, "source_run_id": str(rid), "read_only": True}
                db.add(
                    Contract(
                        id=cid,
                        tenant_id=tid,
                        adapter="algebra",
                        version=1,
                        title=f"Legacy Edge Contract ({str(rid)[:8]})",
                        canonical_spec=spec,
                        spec_hash=sha256_canonical(spec),
                        ambiguities=["migrated_edge_legacy_readonly"],
                        classification="internal",
                        approval_state="superseded",
                        proposed_by="migration",
                        created_by=str(r.get("created_by") or "migration"),
                    )
                )
                db.flush()
            result_json = r.get("result_json")
            if isinstance(result_json, str):
                result_json = json.loads(result_json)
            db.add(
                Run(
                    id=rid,
                    tenant_id=tid,
                    contract_id=cid,
                    input_hash=str(r.get("content_hash") or hashlib.sha256(str(rid).encode()).hexdigest()),
                    idempotency_key=f"legacy-d1-{rid}",
                    request_hash=sha256_canonical({"legacy_run_id": str(rid)}),
                    state="COMPLETED",
                    result_status=str(r.get("result_status") or "UNKNOWN"),
                    local_only=True,
                    origin_authority="edge_d1_legacy",
                    summary_json={
                        "read_only_legacy": True,
                        "origin_authority": "edge_d1_legacy",
                        "migrated_at": datetime.now(UTC).isoformat(),
                        "legacy_content_hash": r.get("content_hash"),
                    },
                    created_by=str(r.get("created_by") or "migration"),
                )
            )
            db.flush()

    if not apply:
        db.rollback()
    else:
        db.execute(text("SELECT 1"))
    return {
        "mode": "apply" if apply else "dry_run",
        "counts": counts,
        "conflicts": conflicts,
        "export_sha256": sha256_canonical(export),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Reconcile a D1 JSON export into PostgreSQL.")
    parser.add_argument("--input", required=True, help="Path to D1 JSON export file")
    parser.add_argument("--apply", action="store_true", help="Write changes (default is dry-run)")
    args = parser.parse_args()

    payload = json.loads(Path(args.input).read_text(encoding="utf-8"))
    with session_scope() as db:
        report = reconcile_export(db, payload, apply=args.apply)
    print(json.dumps(report, indent=2, sort_keys=True))
    return 0 if report["counts"]["conflicts"] == 0 else 2


if __name__ == "__main__":
    raise SystemExit(main())
