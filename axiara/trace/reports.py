"""Versioned report generator for Axiara Trace (JSON, Markdown, CSV with formula-injection escaping)."""

from __future__ import annotations

import csv
import io
import json
from datetime import UTC, datetime
from typing import Any

from axiara.core.canonical import sha256_canonical
from axiara.trace.manifests import sign_manifest

_FORMULA_PREFIXES = ("=", "+", "-", "@", "|", "\t", "\r", "\n")


def escape_csv_cell(value: Any) -> str:
    """Prevent spreadsheet formula injection (CWE-1236) in CSV exports, including leading whitespace/newlines."""
    if value is None:
        return ""
    text = str(value)
    if not text:
        return ""
    stripped = text.lstrip(" \t\r\n\v\f\u00a0")
    if text[0] in _FORMULA_PREFIXES or (stripped and stripped[0] in _FORMULA_PREFIXES):
        return "'" + text
    return text


def _escape_md_cell(value: Any) -> str:
    return str(value or "").replace("`", "\\`").replace("|", "\\|").replace("\r", " ").replace("\n", " ")


def build_report_document(
    *,
    run_id: str,
    tenant_id: str,
    contract_version: int,
    contract_spec_hash: str,
    adapter: str,
    run_state: str,
    result_status: str,
    local_only: bool,
    claims: list[dict[str, Any]],
    evidence: list[dict[str, Any]],
    signing_secret: str | None = None,
    signing_key_id: str | None = None,
    snapshot_sha256: str | None = None,
    contract_id: str | None = None,
) -> dict[str, Any]:
    repro_parts = [
        "python -m axiara.trace.replay",
        f"--tenant-id {tenant_id}",
        f"--run-id {run_id}",
        f"--expected-contract-hash {contract_spec_hash}",
    ]
    if snapshot_sha256:
        repro_parts.append(f"--expected-snapshot-sha256 {snapshot_sha256}")
    repro_cmd = " ".join(repro_parts)
    signed = bool(signing_secret)
    body: dict[str, Any] = {
        "schema_version": "axiara-report-v1",
        "generated_at": datetime.now(UTC).isoformat(),
        "product": "Axiara",
        "components": {
            "ai_engine": "Axiara Reason",
            "verification_engine": "Axiara Verify",
            "evidence_system": "Axiara Trace",
            "privacy_layer": "Axiara Shield",
        },
        "run_id": run_id,
        "tenant_id": tenant_id,
        "adapter": adapter,
        "contract_id": contract_id,
        "contract_version": contract_version,
        "contract_spec_hash": contract_spec_hash,
        "snapshot_sha256": snapshot_sha256,
        "execution_state": run_state,
        "result_status": result_status,
        "local_only": local_only,
        "signed": signed,
        "signing_key_id": signing_key_id if signed else None,
        "reproduction_command": repro_cmd,
        "disclaimer": (
            "Execution completion (COMPLETED) does not imply correctness. "
            "Formal counterexamples are hypothetical assignments, not observed real-world events. "
            "Signed manifests prove byte consistency, not authenticity of real-world observations."
        ),
        "claims": claims,
        "evidence": evidence,
    }
    content_hash = sha256_canonical(body)
    signature = sign_manifest(signing_secret, body) if signing_secret else ""
    return {
        "manifest": body,
        "content_hash": content_hash,
        "manifest_signature": signature,
        "signing_key_id": signing_key_id if signed else None,
    }


def render_report_json(report: dict[str, Any]) -> bytes:
    return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=False).encode("utf-8")


def render_report_markdown(report: dict[str, Any]) -> bytes:
    m = report["manifest"]
    lines = [
        f"# Axiara Verification Report — Run `{m['run_id']}`",
        "",
        f"- **Adapter:** `{m['adapter']}`",
        f"- **Execution State:** `{m['execution_state']}`",
        f"- **Verification Result:** `{m['result_status']}`",
        f"- **Local-Only Mode:** `{m['local_only']}`",
        f"- **Contract Version:** `{m['contract_version']}` (`{m['contract_spec_hash'][:16]}...`)",
        f"- **Snapshot SHA-256:** `{m['snapshot_sha256'] or 'N/A'}`",
        f"- **Manifest Hash:** `{report['content_hash']}`",
        f"- **Signature:** `{'Signed (kid=' + str(m.get('signing_key_id') or 'v1') + ')' if report.get('manifest_signature') else 'Unsigned export'}`",
        f"- **Reproduction:** `{m.get('reproduction_command', 'N/A')}`",
        "",
        f"> {m['disclaimer']}",
        "",
        "## Claims",
        "",
        "| Claim Key | Status | Reason Code | Stale | Checker Version |",
        "|---|---|---|---|---|",
    ]
    for c in m["claims"]:
        lines.append(
            f"| `{_escape_md_cell(c.get('claim_key'))}` | `{_escape_md_cell(c.get('status'))}` "
            f"| `{_escape_md_cell(c.get('reason_code'))}` | `{_escape_md_cell(c.get('is_stale', False))}` "
            f"| `{_escape_md_cell(c.get('checker_version'))}` |"
        )
    lines.append("")
    return "\n".join(lines).encode("utf-8")


def render_report_csv(report: dict[str, Any]) -> bytes:
    m = report["manifest"]
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["claim_id", "claim_key", "status", "reason_code", "is_stale", "checker_version", "predicate"])
    for c in m["claims"]:
        writer.writerow(
            [
                escape_csv_cell(c.get("id")),
                escape_csv_cell(c.get("claim_key")),
                escape_csv_cell(c.get("status")),
                escape_csv_cell(c.get("reason_code")),
                escape_csv_cell(c.get("is_stale")),
                escape_csv_cell(c.get("checker_version")),
                escape_csv_cell(c.get("predicate")),
            ]
        )
    return buf.getvalue().encode("utf-8")
