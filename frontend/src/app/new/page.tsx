"use client";

import { useMutation, useQueryClient } from "@tanstack/react-query";
import { AlertTriangle, Eye, Play, ShieldCheck } from "lucide-react";
import { useRouter } from "next/navigation";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";
import {
  apiFetch,
  makeIdempotencyKey,
  type ContractItem,
  type PrivacyPreviewResult,
  type RunSummary,
} from "@/lib/api";
import { useSession } from "@/lib/session";

interface BranchRow {
  guard: string;
  kind: "expression" | "none" | "all_reals" | "predicate";
  solution_expr: string;
}

function NewVerificationContent() {
  const router = useRouter();
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const [adapter, setAdapter] = useState<"algebra" | "sql">("algebra");
  const [title, setTitle] = useState("Rational equation — unguarded candidate");
  const [classification, setClassification] = useState<"public" | "internal" | "confidential" | "unclassified">("public");
  const [localOnly, setLocalOnly] = useState(true);
  const [autoApprove, setAutoApprove] = useState(true);

  // Algebra fields
  const [variable, setVariable] = useState("x");
  const [parameters, setParameters] = useState("a, b");
  const [predicate, setPredicate] = useState("(x^2 - a^2) / (x - a) = b");
  const [domains, setDomains] = useState("");
  const [assumptions, setAssumptions] = useState("real numbers");
  const [branches, setBranches] = useState<BranchRow[]>([
    { guard: "true", kind: "expression", solution_expr: "b - a" },
  ]);

  // SQL fields
  const [snapshotId, setSnapshotId] = useState("");
  const [tableName, setTableName] = useState("observations");
  const [candidateSql, setCandidateSql] = useState(
    "SELECT CAST(SUM(CASE WHEN value > 300 THEN 1 ELSE 0 END) AS DOUBLE) / NULLIF(COUNT(value), 0) AS frac FROM observations WHERE element = 'TMAX' AND obs_date = '2024-07-15' AND value IS NOT NULL AND COALESCE(qflag, '') = ''",
  );
  const [oracleKind, setOracleKind] = useState<"ghcn_fraction_exceeding" | "generic_metric" | "none">(
    "ghcn_fraction_exceeding",
  );
  const [targetDate, setTargetDate] = useState("2024-07-15");
  const [thresholdC, setThresholdC] = useState("30.0");
  const [resultColumn, setResultColumn] = useState("frac");

  const [preview, setPreview] = useState<PrivacyPreviewResult | null>(null);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);

  const loadUnguardedExample = () => {
    setAdapter("algebra");
    setTitle("Rational equation — unguarded (expect DISPROVED)");
    setVariable("x");
    setParameters("a, b");
    setPredicate("(x^2 - a^2) / (x - a) = b");
    setDomains("a = a");
    setAssumptions("real numbers");
    setBranches([{ guard: "true", kind: "expression", solution_expr: "b - a" }]);
    setPreview(null);
  };

  const loadRepairedExample = () => {
    setAdapter("algebra");
    setTitle("Rational equation — guarded repair (expect PROVED_SCOPED)");
    setVariable("x");
    setParameters("a, b");
    setPredicate("(x^2 - a^2) / (x - a) = b");
    setDomains("a = a");
    setAssumptions("real numbers, x != a");
    setBranches([
      { guard: "b != 2*a", kind: "expression", solution_expr: "b - a" },
      { guard: "b = 2*a", kind: "none", solution_expr: "" },
    ]);
    setPreview(null);
  };

  const handlePreview = async () => {
    setErrorMsg(null);
    try {
      const paramList = parameters
        .split(",")
        .map((s) => s.trim())
        .filter(Boolean);
      const domList = domains
        .split("\n")
        .map((s) => s.trim())
        .filter(Boolean);

      const res = await apiFetch<PrivacyPreviewResult>("/v1/privacy/preview", {
        method: "POST",
        token,
        workspaceId,
        body: {
          adapter,
          classification,
          local_only: localOnly,
          variable: adapter === "algebra" ? variable.trim() : undefined,
          parameters: adapter === "algebra" ? paramList : [],
          predicate_expr: adapter === "algebra" ? predicate.trim() : undefined,
          domain_constraints: adapter === "algebra" ? domList : [],
          real_columns:
            adapter === "sql"
              ? [
                  { name: "station_id", data_type: "string" },
                  { name: "obs_date", data_type: "string" },
                  { name: "element", data_type: "string" },
                  { name: "value", data_type: "float", unit_category: "temperature" },
                  { name: "qflag", data_type: "string" },
                ]
              : [],
        },
      });
      setPreview(res);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Privacy preview failed");
    }
  };

  const submitMutation = useMutation({
    mutationFn: async () => {
      setErrorMsg(null);
      let spec: Record<string, unknown>;
      if (adapter === "algebra") {
        spec = {
          adapter: "algebra",
          variable: variable.trim(),
          parameters: parameters
            .split(",")
            .map((s) => s.trim())
            .filter(Boolean),
          predicate: predicate.trim(),
          domain_constraints: domains
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
          candidate_branches: branches.map((b) => ({
            guard: b.guard.trim(),
            kind: b.kind,
            solution_expr: b.kind === "none" || b.kind === "all_reals" ? null : b.solution_expr.trim(),
          })),
          assumptions: assumptions
            .split("\n")
            .map((s) => s.trim())
            .filter(Boolean),
        };
      } else {
        if (!snapshotId.trim()) {
          throw new Error("Approved snapshot ID is required for SQL verification. Create/approve one on the Sources page.");
        }
        spec = {
          adapter: "sql",
          snapshot_id: snapshotId.trim(),
          table_name: tableName.trim(),
          columns: [
            { name: "station_id", duckdb_type: "VARCHAR" },
            { name: "obs_date", duckdb_type: "VARCHAR" },
            { name: "element", duckdb_type: "VARCHAR" },
            { name: "value", duckdb_type: "DOUBLE" },
            { name: "qflag", duckdb_type: "VARCHAR" },
          ],
          candidate_sql: candidateSql.trim(),
          oracle_kind: oracleKind,
          result_column: resultColumn.trim(),
          units: oracleKind === "ghcn_fraction_exceeding" ? "tenths_celsius" : "",
          target_date: oracleKind === "ghcn_fraction_exceeding" ? targetDate.trim() : null,
          threshold_celsius: oracleKind === "ghcn_fraction_exceeding" ? Number(thresholdC) : null,
          accepted_qflags: oracleKind === "ghcn_fraction_exceeding" ? [""] : null,
        };
      }

      const contract = await apiFetch<ContractItem>("/v1/contracts", {
        method: "POST",
        token,
        workspaceId,
        body: { title: title.trim(), adapter, spec, classification },
      });

      if (autoApprove && (contract.approval_state === "needs_review" || contract.approval_state === "draft")) {
        await apiFetch(`/v1/contracts/${contract.id}/approve`, {
          method: "POST",
          token,
          workspaceId,
          body: { decision: "approved" },
        });
      }

      const run = await apiFetch<RunSummary>("/v1/runs", {
        method: "POST",
        token,
        workspaceId,
        headers: { "Idempotency-Key": makeIdempotencyKey("run") },
        body: { contract_id: contract.id, local_only: localOnly, execute_sync: true },
      });
      return run;
    },
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
      router.push(`/runs/view?id=${encodeURIComponent(run.id)}`);
    },
    onError: (err) => {
      setErrorMsg(err instanceof Error ? err.message : "Verification submission failed");
    },
  });

  return (
    <div className="grid gap-8 lg:grid-cols-12">
      <div className="min-w-0 space-y-6 lg:col-span-8">
        <div>
          <h1 className="text-2xl font-semibold tracking-tight">Check a proposed answer</h1>
          <p className="mt-1 text-sm text-[var(--ink-secondary)]">
            Describe the problem and the answer you want to check. Axiara runs independent checks against the assumptions you provide.
          </p>
        </div>

        <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-5">
          {/* Adapter Switch + Example loaders */}
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[var(--line)] pb-4">
            <div className="flex gap-1 rounded-md border border-[var(--line)] bg-[var(--bg)] p-1">
              {(["algebra", "sql"] as const).map((kind) => (
                <button
                  key={kind}
                  type="button"
                  onClick={() => {
                    setAdapter(kind);
                    setPreview(null);
                  }}
                  className={`btn-press rounded px-3 py-1.5 text-xs font-medium capitalize ${
                    adapter === kind ? "bg-[var(--ink)] text-white" : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                  }`}
                >
                  {kind === "algebra" ? "Math equation" : "SQL / data"}
                </button>
              ))}
            </div>
            {adapter === "algebra" && (
              <div className="flex flex-wrap gap-2">
                <button
                  type="button"
                  onClick={loadUnguardedExample}
                  className="btn-press rounded-md border border-[var(--line)] px-2.5 py-1.5 text-xs text-[var(--ink-secondary)] hover:border-[var(--ink)] hover:text-[var(--ink)]"
                >
                  Try an answer with a missing case
                </button>
                <button
                  type="button"
                  onClick={loadRepairedExample}
                  className="btn-press rounded-md border border-[var(--line)] px-2.5 py-1.5 text-xs text-[var(--ink-secondary)] hover:border-[var(--ink)] hover:text-[var(--ink)]"
                >
                  Try the corrected answer
                </button>
              </div>
            )}
          </div>

          <div className="grid gap-4 sm:grid-cols-2">
            <div className="sm:col-span-2">
              <label htmlFor="contract-title" className="block text-xs font-medium text-[var(--ink-secondary)]">Name this check</label>
              <input id="contract-title"
                value={title}
                onChange={(e) => setTitle(e.target.value)}
                className="mt-1 h-10 w-full rounded-md border border-[var(--line)] px-3 text-sm"
              />
            </div>

            <div>
              <label htmlFor="contract-classification" className="block text-xs font-medium text-[var(--ink-secondary)]">Data classification</label>
              <select id="contract-classification"
                value={classification}
                onChange={(e) => setClassification(e.target.value as typeof classification)}
                className="mt-1 h-10 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-sm"
              >
                <option value="public">public</option>
                <option value="internal">internal</option>
                <option value="confidential">confidential</option>
                <option value="unclassified">unclassified</option>
              </select>
            </div>

            <div className="flex flex-col justify-end gap-2 pb-1">
              <label className="inline-flex cursor-pointer items-center gap-2 text-sm">
                <input
                  type="checkbox"
                  checked={localOnly}
                  onChange={(e) => setLocalOnly(e.target.checked)}
                  className="h-4 w-4 rounded border-[var(--line-strong)]"
                />
                <span>Keep this check local (no external AI)</span>
              </label>
              <label className="inline-flex cursor-pointer items-center gap-2 text-xs text-[var(--ink-secondary)]">
                <input
                  type="checkbox"
                  checked={autoApprove}
                  onChange={(e) => setAutoApprove(e.target.checked)}
                  className="h-3.5 w-3.5 rounded border-[var(--line-strong)]"
                />
                <span>I approve these assumptions for this check</span>
              </label>
            </div>
          </div>

          {adapter === "algebra" ? (
            <div className="space-y-4 border-t border-[var(--line)] pt-5">
              <div><h2 className="text-sm font-semibold">Describe the equation</h2><p className="mt-1 text-xs text-[var(--ink-muted)]">Enter the original equation, its variables, and the answer you want to test. Add conditions wherever an answer only applies in certain cases.</p></div>
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label htmlFor="algebra-variable" className="block text-xs font-medium text-[var(--ink-secondary)]">Unknown variable</label>
                  <input id="algebra-variable"
                    value={variable}
                    onChange={(e) => setVariable(e.target.value)}
                    className="mt-1 h-10 w-full rounded-md border border-[var(--line)] px-3 font-mono text-sm"
                  />
                </div>
                <div className="sm:col-span-2">
                  <label htmlFor="algebra-parameters" className="block text-xs font-medium text-[var(--ink-secondary)]">Parameters (comma-separated)</label>
                  <input id="algebra-parameters"
                    value={parameters}
                    onChange={(e) => setParameters(e.target.value)}
                    className="mt-1 h-10 w-full rounded-md border border-[var(--line)] px-3 font-mono text-sm"
                    placeholder="a, b"
                  />
                </div>
              </div>

              <div>
                <label htmlFor="algebra-predicate" className="block text-xs font-medium text-[var(--ink-secondary)]">Equation to check</label>
                <input id="algebra-predicate"
                  value={predicate}
                  onChange={(e) => setPredicate(e.target.value)}
                  className="mt-1 h-10 w-full rounded-md border border-[var(--line)] px-3 font-mono text-sm"
                />
              </div>

              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="algebra-domains" className="block text-xs font-medium text-[var(--ink-secondary)]">
                    Limits on parameters (one per line)
                  </label>
                  <textarea id="algebra-domains"
                    rows={2}
                    value={domains}
                    onChange={(e) => setDomains(e.target.value)}
                    className="mt-1 w-full rounded-md border border-[var(--line)] p-2.5 font-mono text-xs"
                    placeholder="e.g. a > 0"
                  />
                </div>
                <div>
                  <label htmlFor="algebra-assumptions" className="block text-xs font-medium text-[var(--ink-secondary)]">
                    Assumptions (one per line)
                  </label>
                  <textarea id="algebra-assumptions"
                    rows={2}
                    value={assumptions}
                    onChange={(e) => setAssumptions(e.target.value)}
                    className="mt-1 w-full rounded-md border border-[var(--line)] p-2.5 font-mono text-xs"
                  />
                </div>
              </div>

              <div className="space-y-2">
                <div className="flex items-center justify-between">
                  <label className="block text-xs font-medium text-[var(--ink-secondary)]">
                    Proposed answers and when they apply
                  </label>
                  <button
                    type="button"
                    onClick={() =>
                      setBranches((prev) => [...prev, { guard: "true", kind: "none", solution_expr: "" }])
                    }
                    className="text-xs font-medium text-[var(--accent)] hover:underline"
                  >
                    + Add branch
                  </button>
                </div>
                {branches.map((branch, idx) => (
                  <div key={idx} className="grid gap-2 sm:grid-cols-12">
                    <input
                      aria-label={`Branch ${idx + 1} guard`}
                      value={branch.guard}
                      onChange={(e) =>
                        setBranches((prev) =>
                          prev.map((row, i) => (i === idx ? { ...row, guard: e.target.value } : row)),
                        )
                      }
                      placeholder="guard e.g. b != 2*a"
                      className="h-9 rounded-md border border-[var(--line)] px-2.5 font-mono text-xs sm:col-span-4"
                    />
                    <select
                      aria-label={`Branch ${idx + 1} kind`}
                      value={branch.kind}
                      onChange={(e) =>
                        setBranches((prev) =>
                          prev.map((row, i) =>
                            i === idx ? { ...row, kind: e.target.value as BranchRow["kind"] } : row,
                          ),
                        )
                      }
                      className="h-9 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 font-mono text-xs sm:col-span-3"
                    >
                      <option value="expression">expression (x = …)</option>
                      <option value="predicate">predicate (formula)</option>
                      <option value="none">none (no solution)</option>
                      <option value="all_reals">all_reals</option>
                    </select>
                    <input
                      aria-label={`Branch ${idx + 1} solution`}
                      disabled={branch.kind === "none" || branch.kind === "all_reals"}
                      value={branch.solution_expr}
                      onChange={(e) =>
                        setBranches((prev) =>
                          prev.map((row, i) => (i === idx ? { ...row, solution_expr: e.target.value } : row)),
                        )
                      }
                      placeholder="solution e.g. b - a"
                      className="h-9 rounded-md border border-[var(--line)] px-2.5 font-mono text-xs disabled:bg-[var(--bg)] sm:col-span-4"
                    />
                    {branches.length > 1 && (
                      <button
                        type="button"
                        aria-label={`Remove branch ${idx + 1}`}
                        onClick={() => setBranches((prev) => prev.filter((_, i) => i !== idx))}
                        className="h-9 rounded-md border border-[var(--line)] text-xs text-[var(--ink-muted)] hover:text-[var(--disproved)] sm:col-span-1"
                      >
                        ×
                      </button>
                    )}
                  </div>
                ))}
              </div>
            </div>
          ) : (
            <div className="space-y-4 border-t border-[var(--line)] pt-5">
              <div className="grid gap-4 sm:grid-cols-2">
                <div>
                  <label htmlFor="sql-snapshot" className="block text-xs font-medium text-[var(--ink-secondary)]">Approved snapshot ID</label>
                  <input id="sql-snapshot"
                    value={snapshotId}
                    onChange={(e) => setSnapshotId(e.target.value)}
                    placeholder="Paste UUID from Sources page"
                    className="mt-1 h-10 w-full rounded-md border border-[var(--line)] px-3 font-mono text-xs"
                  />
                </div>
                <div>
                  <label htmlFor="sql-oracle" className="block text-xs font-medium text-[var(--ink-secondary)]">Independent oracle</label>
                  <select id="sql-oracle"
                    value={oracleKind}
                    onChange={(e) => setOracleKind(e.target.value as typeof oracleKind)}
                    className="mt-1 h-10 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-sm"
                  >
                    <option value="ghcn_fraction_exceeding">GHCN-Daily TMAX fraction</option>
                    <option value="generic_metric">Generic metric</option>
                    <option value="none">None (returns UNKNOWN)</option>
                  </select>
                </div>
              </div>
              <div className="grid gap-4 sm:grid-cols-3">
                <div>
                  <label htmlFor="sql-table" className="block text-xs font-medium text-[var(--ink-secondary)]">Table alias</label>
                  <input id="sql-table"
                    value={tableName}
                    onChange={(e) => setTableName(e.target.value)}
                    className="mt-1 h-9 w-full rounded-md border border-[var(--line)] px-2.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <label htmlFor="sql-date" className="block text-xs font-medium text-[var(--ink-secondary)]">Target date</label>
                  <input id="sql-date"
                    value={targetDate}
                    onChange={(e) => setTargetDate(e.target.value)}
                    className="mt-1 h-9 w-full rounded-md border border-[var(--line)] px-2.5 font-mono text-xs"
                  />
                </div>
                <div>
                  <span className="block text-xs font-medium text-[var(--ink-secondary)]">Result col / Threshold °C</span>
                  <div className="mt-1 flex gap-2">
                    <input
                      aria-label="Result column"
                      value={resultColumn}
                      onChange={(e) => setResultColumn(e.target.value)}
                      className="h-9 w-1/2 rounded-md border border-[var(--line)] px-2 font-mono text-xs"
                    />
                    <input
                      aria-label="Threshold in degrees Celsius"
                      value={thresholdC}
                      onChange={(e) => setThresholdC(e.target.value)}
                      className="h-9 w-1/2 rounded-md border border-[var(--line)] px-2 font-mono text-xs"
                    />
                  </div>
                </div>
              </div>
              <div>
                <label htmlFor="sql-candidate" className="block text-xs font-medium text-[var(--ink-secondary)]">
                  Candidate read-only SQL (DuckDB dialect)
                </label>
                <textarea id="sql-candidate"
                  rows={4}
                  value={candidateSql}
                  onChange={(e) => setCandidateSql(e.target.value)}
                  className="mt-1 w-full rounded-md border border-[var(--line)] p-3 font-mono text-xs leading-relaxed"
                />
              </div>
            </div>
          )}

          {errorMsg && (
            <div className="flex items-start gap-2 rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] p-3 text-xs text-[var(--disproved)]">
              <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
              <span>{errorMsg}</span>
            </div>
          )}

          <div className="flex flex-wrap items-center justify-end gap-3 border-t border-[var(--line)] pt-4">
            <button
              type="button"
              onClick={handlePreview}
              className="btn-press inline-flex h-10 items-center gap-2 rounded-md border border-[var(--line-strong)] bg-[var(--surface)] px-4 text-sm font-medium hover:border-[var(--ink)]"
            >
              <Eye className="h-4 w-4" aria-hidden="true" />
              Preview data sharing
            </button>
            <button
              type="button"
              disabled={submitMutation.isPending}
              onClick={() => submitMutation.mutate()}
              className="btn-press inline-flex h-10 items-center gap-2 rounded-md bg-[var(--accent)] px-5 text-sm font-medium text-white hover:bg-[var(--accent-hover)] disabled:opacity-60"
            >
              <Play className="h-4 w-4" aria-hidden="true" />
              {submitMutation.isPending ? "Verifying…" : "Run Verification"}
            </button>
          </div>
        </div>
      </div>

      {/* Right sidebar: Axiara Shield live preview */}
      <aside className="min-w-0 lg:col-span-4">
        <div className="sticky top-20 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 space-y-4">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">Data sharing preview</h2>
          </div>
          <p className="body-pretty text-xs leading-relaxed text-[var(--ink-secondary)]">
            See what the privacy policy permits Axiara to send to an external AI provider.
          </p>

          {!preview ? (
            <div className="rounded-md border border-dashed border-[var(--line-strong)] bg-[var(--bg)] p-4 text-xs text-[var(--ink-muted)]">
              Choose <strong>Preview data sharing</strong> to see the decision and the permitted data before running the check.
            </div>
          ) : (
            <div className="space-y-3 text-xs">
              <div className="flex items-center justify-between">
                <span className="text-[var(--ink-muted)]">Decision</span>
                <span
                  className={`rounded-full px-2.5 py-0.5 font-mono text-[11px] font-medium ${
                    preview.egress_allowed
                      ? "bg-[var(--proved-bg)] text-[var(--proved)]"
                      : "bg-[var(--surface-muted)] text-[var(--ink)]"
                  }`}
                >
                  {preview.decision}
                </span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[var(--ink-muted)]">External sharing allowed</span>
                <span className="font-mono font-medium">{preview.egress_allowed ? "Yes" : "No"}</span>
              </div>
              <div className="flex items-center justify-between">
                <span className="text-[var(--ink-muted)]">Policy version</span>
                <span className="tabular-nums font-mono">v{preview.policy_version}</span>
              </div>
              <div>
                <p className="text-[var(--ink-muted)]">Reason codes</p>
                <p className="mt-1 font-mono text-[11px] text-[var(--ink)]">
                  {preview.reason_codes.join(", ") || "none"}
                </p>
              </div>
              {preview.detector_hits.length > 0 && (
                <div>
                  <p className="text-[var(--disproved)]">Detector hits</p>
                  <p className="mt-1 font-mono text-[11px] text-[var(--disproved)]">
                    {preview.detector_hits.join(", ")}
                  </p>
                </div>
              )}
              <div>
                <p className="text-[var(--ink-muted)]">Data permitted to be sent</p>
                <pre className="mt-1 max-h-60 overflow-auto rounded-md border border-[var(--line)] bg-[var(--bg)] p-2.5 font-mono text-[11px]">
                  {preview.projected_payload
                    ? JSON.stringify(preview.projected_payload, null, 2)
                    : "null — nothing leaves local boundary"}
                </pre>
              </div>
            </div>
          )}
        </div>
      </aside>
    </div>
  );
}

export default function NewVerificationPage() {
  return (
    <AppShell>
      <NewVerificationContent />
    </AppShell>
  );
}
