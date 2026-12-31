"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Check, CheckCircle2, ChevronRight, Copy, Download, HelpCircle, StopCircle, XCircle } from "lucide-react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { VerificationBadge } from "@/components/StatusBadge";
import {
  API_BASE,
  ApiError,
  apiFetch,
  makeIdempotencyKey,
  type ClaimEvidenceResponse,
  type ClaimSummary,
  type ContractItem,
  type ExportResult,
  type ExportVersionItem,
  type RunSummary,
} from "@/lib/api";
import { useSession } from "@/lib/session";

interface ActivityEventRow {
  id: string;
  event: string;
  data: Record<string, unknown>;
}

interface EvaluationTraceLike {
  assignment?: Record<string, string>;
  predicate_expr?: string;
  predicate_value?: string;
  predicate_note?: string | null;
  candidate_expr?: string;
  candidate_value?: string;
  candidate_note?: string | null;
}

function outcomePresentation(
  status: string,
  state: string,
  cancelRequested: boolean,
): { label: string; subtitle: string; tone: "proved" | "disproved" | "unknown" } {
  if (cancelRequested && state !== "CANCELLED" && state !== "COMPLETED" && state !== "FAILED" && state !== "REJECTED") {
    return {
      label: "Cancellation requested",
      subtitle: "Waiting for verification to stop before marking this run cancelled.",
      tone: "unknown",
    };
  }
  if (state === "CANCELLED") {
    return { label: "Cancelled", subtitle: "Verification stopped before completion.", tone: "unknown" };
  }
  switch (status) {
    case "PROVED_SCOPED":
      return {
        label: "Verified",
        subtitle: "Your proposed answer is equivalent within the stated real-number scope.",
        tone: "proved",
      };
    case "TESTED_SNAPSHOT":
      return {
        label: "Verified on snapshot",
        subtitle: "The query matched the independent calculation on this dataset snapshot.",
        tone: "proved",
      };
    case "DISPROVED":
      return {
        label: "Disproved",
        subtitle: "A counterexample shows the proposed answer is not equivalent.",
        tone: "disproved",
      };
    case "REJECTED":
      return {
        label: "Unknown",
        subtitle: "Input or policy validation rejected this check before verification.",
        tone: "unknown",
      };
    case "PENDING":
      return { label: "In progress", subtitle: "Verification has not finished yet.", tone: "unknown" };
    default:
      return { label: "Unknown", subtitle: "No correctness conclusion was reached.", tone: "unknown" };
  }
}

function StatusPill({ label, tone }: { label: string; tone: "proved" | "disproved" | "unknown" }) {
  const styles =
    tone === "proved"
      ? "border-[var(--proved-border)] bg-[var(--proved-bg)] text-[var(--proved)]"
      : tone === "disproved"
        ? "border-[var(--disproved-border)] bg-[var(--disproved-bg)] text-[var(--disproved)]"
        : "border-[var(--unknown-border)] bg-[var(--unknown-bg)] text-[var(--unknown)]";
  const Icon = tone === "proved" ? CheckCircle2 : tone === "disproved" ? XCircle : HelpCircle;
  return (
    <span className={`inline-flex items-center gap-1.5 rounded-full border px-3 py-1 text-xs font-semibold ${styles}`}>
      <Icon className="h-3.5 w-3.5" aria-hidden="true" />
      {label}
    </span>
  );
}

const LINEAGE_ORDER: Record<string, number> = {
  source: 0,
  snapshot: 1,
  contract: 2,
  run: 3,
  claim: 4,
  evidence: 5,
};

function MetaRow({ label, value, copyable = false }: { label: string; value: string; copyable?: boolean }) {
  const [copied, setCopied] = useState(false);
  return (
    <div className="grid grid-cols-[140px_1fr] items-start gap-3 py-1.5 text-[11px]">
      <dt className="text-[var(--ink-muted)]">{label}</dt>
      <dd className="flex min-w-0 items-start justify-between gap-2">
        <span className="min-w-0 break-all font-mono text-[var(--ink)]">{value}</span>
        {copyable && (
          <button
            type="button"
            aria-label={`Copy ${label}`}
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(value);
                setCopied(true);
                setTimeout(() => setCopied(false), 1500);
              } catch {
                // Clipboard API may be blocked in restricted browser contexts.
              }
            }}
            className="shrink-0 rounded p-0.5 text-[var(--ink-muted)] hover:bg-[var(--surface)] hover:text-[var(--ink)]"
          >
            {copied ? (
              <Check className="h-3 w-3 text-[var(--proved)]" aria-hidden="true" />
            ) : (
              <Copy className="h-3 w-3" aria-hidden="true" />
            )}
          </button>
        )}
      </dd>
    </div>
  );
}

function ClaimPanel({
  claim,
  token,
  workspaceId,
  showClaimStatus,
  onEvidenceLoaded,
}: {
  claim: ClaimSummary;
  token: string | null;
  workspaceId: string | null;
  showClaimStatus: boolean;
  onEvidenceLoaded?: (ev: ClaimEvidenceResponse) => void;
}) {
  const evidenceQuery = useQuery({
    queryKey: ["evidence", workspaceId, claim.id],
    queryFn: () => apiFetch<ClaimEvidenceResponse>(`/v1/claims/${claim.id}/evidence`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && claim.id),
    retry: (n, err) => !(err instanceof ApiError && (err.status === 403 || err.status === 404 || err.status === 501)) && n < 1,
  });

  useEffect(() => {
    if (evidenceQuery.data && onEvidenceLoaded) {
      onEvidenceLoaded(evidenceQuery.data);
    }
  }, [evidenceQuery.data, onEvidenceLoaded]);

  if (evidenceQuery.isPending) {
    return (
      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 text-sm text-[var(--ink-muted)]">
        Loading explanation…
      </section>
    );
  }
  if (evidenceQuery.isError) {
    const msg =
      evidenceQuery.error instanceof ApiError && evidenceQuery.error.status === 403
        ? "You don't have permission to view this claim's evidence."
        : evidenceQuery.error instanceof ApiError && evidenceQuery.error.status === 501
          ? "Claim evidence is not available in this deployment."
          : "Couldn't load claim evidence. Try again.";
    return (
      <section className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] p-5 text-xs text-[var(--disproved)]">
        <p>{msg}</p>
        <button
          type="button"
          onClick={() => void evidenceQuery.refetch()}
          className="mt-2 rounded border border-[var(--disproved-border)] bg-[var(--surface)] px-2.5 py-1 font-medium"
        >
          Retry
        </button>
      </section>
    );
  }

  const ev = evidenceQuery.data;
  const firstCheck = ev.checks[0];
  const details = (firstCheck?.details ?? {}) as Record<string, unknown>;
  const evaluation = (details.evaluation ?? null) as EvaluationTraceLike | null;
  const evidenceSteps = Array.isArray(details.evidence_steps) ? (details.evidence_steps as string[]) : [];
  const assumptions = Array.isArray(details.assumptions) ? (details.assumptions as string[]) : [];
  const notEstablished = typeof details.not_established === "string" ? details.not_established : "";
  const canonical = (ev.claim.canonical_repr ?? {}) as Record<string, unknown>;
  const proposedAnswer = typeof canonical.candidate === "string" ? canonical.candidate : null;
  const claimPres = outcomePresentation(ev.claim.status, "COMPLETED", false);

  return (
    <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-5">
      {(showClaimStatus || ev.claim.is_stale) && (
        <div className="flex flex-wrap items-center justify-between gap-2">
          {showClaimStatus && <StatusPill label={claimPres.label} tone={claimPres.tone} />}
          {ev.claim.is_stale && (
            <span className="rounded border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-2 py-0.5 text-[11px] font-medium text-[var(--disproved)]">
              Outdated — source data changed
            </span>
          )}
        </div>
      )}

      <div className="grid gap-4 sm:grid-cols-2">
        <div>
          <h3 className="text-xs font-medium uppercase tracking-wider text-[var(--ink-muted)]">Question</h3>
          <pre className="mt-1.5 overflow-x-auto rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-sm">
            {ev.claim.predicate}
          </pre>
        </div>
        {proposedAnswer && (
          <div>
            <h3 className="text-xs font-medium uppercase tracking-wider text-[var(--ink-muted)]">Proposed answer</h3>
            <pre className="mt-1.5 overflow-x-auto rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-sm">
              {proposedAnswer === "FALSE" ? "no real solution" : proposedAnswer === "TRUE" ? "all real numbers" : proposedAnswer}
            </pre>
          </div>
        )}
      </div>

      {evaluation && evaluation.assignment && (
        <div className="rounded-lg border border-[var(--disproved-border)] bg-[var(--disproved-bg)] p-4 text-sm text-[var(--disproved)] space-y-1">
          <p className="font-semibold">
            Counterexample at {Object.entries(evaluation.assignment).map(([k, v]) => `${k} ${v.startsWith("in ") ? v : `= ${v}`}`).join(", ")}
          </p>
          <p className="text-xs">
            Original equation: <strong>{evaluation.predicate_value}</strong>{evaluation.predicate_note ? ` (${evaluation.predicate_note})` : ""}
          </p>
          <p className="text-xs">
            Proposed answer: <strong>{evaluation.candidate_value}</strong>{evaluation.candidate_note ? ` (${evaluation.candidate_note})` : ""}
          </p>
        </div>
      )}

      {evidenceSteps.length > 0 && (
        <div>
          <h3 className="text-xs font-medium uppercase tracking-wider text-[var(--ink-muted)]">Explanation</h3>
          <ul className="mt-2 space-y-1.5 text-sm leading-relaxed text-[var(--ink-secondary)]">
            {evidenceSteps.map((step, i) => (
              <li key={i}>{step}</li>
            ))}
          </ul>
        </div>
      )}

      {(assumptions.length > 0 || notEstablished) && (
        <div className="rounded-lg border border-[var(--line)] bg-[var(--bg)] p-4 text-xs text-[var(--ink-secondary)] space-y-2">
          <h3 className="font-semibold uppercase tracking-wider text-[var(--ink-muted)]">Important assumptions</h3>
          {assumptions.length > 0 && (
            <ul className="list-disc space-y-0.5 pl-4">
              {assumptions.map((a, i) => (
                <li key={i}>{a}</li>
              ))}
            </ul>
          )}
          {notEstablished && (
            <p className="pt-0.5">
              <strong>Not established:</strong> {notEstablished}
            </p>
          )}
        </div>
      )}
    </section>
  );
}

function RunDetailContent() {
  const params = useSearchParams();
  const runId = params.get("id") ?? "";
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const [activityState, setActivityState] = useState<"loading" | "ok" | "unavailable" | "error">("loading");
  const [activityEvents, setActivityEvents] = useState<ActivityEventRow[]>([]);
  const [techOpen, setTechOpen] = useState(false);
  const [exportResult, setExportResult] = useState<ExportResult | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);
  const [exporting, setExporting] = useState(false);
  const [evidenceByClaim, setEvidenceByClaim] = useState<Record<string, ClaimEvidenceResponse>>({});
  const [reviseOpen, setReviseOpen] = useState(false);
  const [reviseJson, setReviseJson] = useState("");
  const [reviseSummary, setReviseSummary] = useState("");
  const [reviseError, setReviseError] = useState<string | null>(null);
  const [reviseBusy, setReviseBusy] = useState(false);

  const runQuery = useQuery({
    queryKey: ["run", workspaceId, runId],
    queryFn: () => apiFetch<RunSummary>(`/v1/runs/${runId}`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && runId),
  });

  const exportsListQuery = useQuery({
    queryKey: ["run-exports", workspaceId, runId],
    queryFn: () => apiFetch<{ exports: ExportVersionItem[] }>(`/v1/runs/${runId}/exports`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && runId),
    retry: (n, err) => !(err instanceof ApiError && (err.status === 403 || err.status === 404 || err.status === 501)) && n < 1,
  });

  const contractQuery = useQuery({
    queryKey: ["contract", workspaceId, runQuery.data?.contract_id],
    queryFn: () => apiFetch<ContractItem>(`/v1/contracts/${runQuery.data!.contract_id}`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && runQuery.data?.contract_id && reviseOpen),
    retry: (n, err) => !(err instanceof ApiError && (err.status === 403 || err.status === 404 || err.status === 501)) && n < 1,
  });

  useEffect(() => {
    if (reviseOpen && contractQuery.data && !reviseJson) {
      setReviseJson(JSON.stringify(contractQuery.data.canonical_spec, null, 2));
    }
  }, [reviseOpen, contractQuery.data, reviseJson]);

  const handleEvidenceLoaded = useCallback((ev: ClaimEvidenceResponse) => {
    setEvidenceByClaim((prev) => (prev[ev.claim.id] ? prev : { ...prev, [ev.claim.id]: ev }));
  }, []);

  useEffect(() => {
    setEvidenceByClaim({});
    setExportResult(null);
    setExportError(null);
  }, [runId, workspaceId]);

  useEffect(() => {
    if (!token || !workspaceId || !runId) return;
    let cancelled = false;
    setActivityState("loading");
    fetch(`${API_BASE}/v1/runs/${runId}/events`, {
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Workspace-Id": workspaceId,
      },
      cache: "no-store",
    })
      .then(async (res) => {
        if (cancelled) return;
        if (res.status === 404 || res.status === 501) {
          setActivityState("unavailable");
          return;
        }
        if (!res.ok) {
          setActivityState("error");
          return;
        }
        const text = await res.text();
        if (cancelled) return;
        const parsed: ActivityEventRow[] = [];
        for (const block of text.split("\n\n")) {
          if (!block.trim() || block.startsWith(":")) continue;
          let id = "";
          let event = "";
          let dataStr = "";
          for (const line of block.split("\n")) {
            if (line.startsWith("id:")) id = line.slice(3).trim();
            if (line.startsWith("event:")) event = line.slice(6).trim();
            if (line.startsWith("data:")) dataStr = line.slice(5).trim();
          }
          if (id && event) {
            try {
              parsed.push({ id, event, data: JSON.parse(dataStr) });
            } catch {
              parsed.push({ id, event, data: { raw: dataStr } });
            }
          }
        }
        setActivityEvents(parsed);
        setActivityState("ok");
      })
      .catch(() => {
        if (!cancelled) setActivityState("error");
      });
    return () => {
      cancelled = true;
    };
  }, [runId, token, workspaceId, runQuery.data?.updated_at]);

  const cancelMutation = useMutation({
    mutationFn: () =>
      apiFetch<RunSummary>(`/v1/runs/${runId}/cancel`, {
        method: "POST",
        token,
        workspaceId,
      }),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["run", workspaceId, runId] });
      queryClient.invalidateQueries({ queryKey: ["runs", workspaceId] });
    },
  });

  const handleExport = async (format: "json" | "markdown" | "csv") => {
    setExportError(null);
    setExporting(true);
    try {
      const res = await apiFetch<ExportResult>(`/v1/runs/${runId}/exports`, {
        method: "POST",
        token,
        workspaceId,
        body: { format },
      });
      setExportResult(res);
      void queryClient.invalidateQueries({ queryKey: ["run-exports", workspaceId, runId] });
      const dlHeaders: Record<string, string> = { "X-Workspace-Id": workspaceId || "" };
      if (token && token !== "better-auth") dlHeaders.Authorization = `Bearer ${token}`;
      const dl = await fetch(`${API_BASE}${res.download_url}`, { headers: dlHeaders });
      if (!dl.ok) throw new Error(`Download failed (${dl.status})`);
      const blob = await dl.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `axiara-report-${runId.slice(0, 8)}.${format === "markdown" ? "md" : format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Export failed");
    } finally {
      setExporting(false);
    }
  };

  const handleDownloadVersion = async (item: ExportVersionItem) => {
    setExportError(null);
    try {
      const dlHeaders: Record<string, string> = { "X-Workspace-Id": workspaceId || "" };
      if (token && token !== "better-auth") dlHeaders.Authorization = `Bearer ${token}`;
      const dl = await fetch(`${API_BASE}${item.download_url}`, { headers: dlHeaders });
      if (!dl.ok) throw new Error(`Download failed (${dl.status})`);
      const blob = await dl.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `axiara-report-${runId.slice(0, 8)}-${item.artifact_id.slice(0, 6)}.${item.format === "markdown" ? "md" : item.format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Download failed");
    }
  };

  const handleCreateRevision = async () => {
    setReviseError(null);
    let parsed: Record<string, unknown>;
    try {
      const raw = JSON.parse(reviseJson);
      if (!raw || typeof raw !== "object" || Array.isArray(raw)) throw new Error("Spec must be a JSON object.");
      parsed = raw as Record<string, unknown>;
    } catch (err) {
      setReviseError(err instanceof Error ? err.message : "Invalid JSON spec.");
      return;
    }
    setReviseBusy(true);
    try {
      const created = await apiFetch<RunSummary>(`/v1/runs/${runId}/revisions`, {
        method: "POST",
        token,
        workspaceId,
        headers: { "Idempotency-Key": makeIdempotencyKey("rev") },
        body: {
          change_summary: reviseSummary.trim() || undefined,
          revised_spec: parsed,
          local_only: runQuery.data?.local_only ?? true,
          execute_sync: true,
        },
      });
      setReviseOpen(false);
      window.location.assign(`/runs/view?id=${encodeURIComponent(created.id)}`);
    } catch (err) {
      setReviseError(err instanceof Error ? err.message : "Revision submission failed.");
    } finally {
      setReviseBusy(false);
    }
  };

  if (runQuery.isPending) {
    return <div className="p-10 text-center text-sm text-[var(--ink-muted)]">Loading run…</div>;
  }
  if (runQuery.isError || !runQuery.data) {
    return (
      <div className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] p-6 text-sm text-[var(--disproved)]">
        Failed to load run. <Link href="/ask" className="underline">Back to Ask</Link>
      </div>
    );
  }

  const run = runQuery.data;
  const pres = outcomePresentation(run.result_status, run.state, run.cancel_requested);
  const claims = run.claims ?? [];
  const evidenceList = claims.map((c) => evidenceByClaim[c.id]).filter(Boolean);
  const canCancel =
    run.state !== "COMPLETED" &&
    run.state !== "CANCELLED" &&
    run.state !== "FAILED" &&
    run.state !== "REJECTED";

  return (
    <div className="space-y-6">
      {/* Default answer-first summary */}
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div className="space-y-2">
          <Link href="/ask" className="inline-flex items-center gap-1 text-xs text-[var(--ink-muted)] hover:text-[var(--ink)]">
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Back to Ask
          </Link>
          <div>
            <StatusPill label={pres.label} tone={pres.tone} />
          </div>
          <h1 className="text-2xl font-semibold tracking-tight">{pres.subtitle}</h1>
        </div>

        <div className="flex flex-wrap items-center gap-2 pt-5">
          <button
            type="button"
            onClick={() => {
              setReviseError(null);
              setReviseOpen((v) => !v);
            }}
            className="btn-press inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-medium hover:border-[var(--ink)]"
          >
            Revise &amp; rerun
          </button>
          <button
            type="button"
            disabled={exporting}
            onClick={() => void handleExport("markdown")}
            className="btn-press inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-medium hover:border-[var(--ink)] disabled:opacity-60"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {exporting ? "Exporting…" : "Export report"}
          </button>
          {canCancel && (
            <button
              type="button"
              disabled={cancelMutation.isPending || run.cancel_requested}
              onClick={() => cancelMutation.mutate()}
              className="btn-press inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3 text-xs font-medium text-[var(--disproved)] disabled:opacity-60"
            >
              <StopCircle className="h-3.5 w-3.5" aria-hidden="true" />
              {run.cancel_requested ? "Cancellation requested" : cancelMutation.isPending ? "Requesting…" : "Cancel"}
            </button>
          )}
        </div>
      </div>

      {cancelMutation.isError && (
        <p className="text-xs text-[var(--disproved)]">
          Could not request cancellation. {cancelMutation.error instanceof Error ? cancelMutation.error.message : "Try again."}
        </p>
      )}
      {exportError && <p className="text-xs text-[var(--disproved)]">{exportError}</p>}
      {run.parent_run_id && (
        <p className="text-xs text-[var(--ink-secondary)]">
          Revision of{" "}
          <Link href={`/runs/view?id=${encodeURIComponent(run.parent_run_id)}`} className="font-mono text-[var(--accent)] hover:underline">
            {run.parent_run_id.slice(0, 8)}…
          </Link>
          {run.change_summary ? ` — ${run.change_summary}` : ""}
        </p>
      )}
      {reviseOpen && (
        <section className="space-y-3 rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5 text-xs">
          <div className="flex items-center justify-between">
            <h2 className="text-sm font-semibold">Revise &amp; rerun</h2>
            <button type="button" onClick={() => setReviseOpen(false)} className="text-[var(--ink-muted)] hover:text-[var(--ink)]">
              Close
            </button>
          </div>
          {contractQuery.isPending ? (
            <p className="text-[var(--ink-muted)]">Loading contract spec…</p>
          ) : contractQuery.isError ? (
            <p className="text-[var(--disproved)]">
              {contractQuery.error instanceof ApiError && contractQuery.error.status === 501
                ? "Revisions are not available in this deployment yet (requires the Python verification API)."
                : "Couldn't load the contract specification to revise."}
            </p>
          ) : (
            <>
              <label className="block space-y-1">
                <span className="font-medium text-[var(--ink-secondary)]">Change summary</span>
                <input
                  value={reviseSummary}
                  onChange={(e) => setReviseSummary(e.target.value)}
                  maxLength={512}
                  placeholder="Describe the repair or updated assumption"
                  className="h-9 w-full rounded-md border border-[var(--line)] px-3 text-xs"
                />
              </label>
              <label className="block space-y-1">
                <span className="font-medium text-[var(--ink-secondary)]">Revised contract spec (JSON)</span>
                <textarea
                  rows={10}
                  value={reviseJson}
                  onChange={(e) => setReviseJson(e.target.value)}
                  className="w-full rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-[11px]"
                />
              </label>
              {reviseError && <p className="text-[var(--disproved)]">{reviseError}</p>}
              <button
                type="button"
                disabled={reviseBusy || !reviseJson.trim()}
                onClick={() => void handleCreateRevision()}
                className="btn-press h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white disabled:opacity-50"
              >
                {reviseBusy ? "Submitting revision…" : "Submit new version"}
              </button>
            </>
          )}
        </section>
      )}
      {exportResult && (
        <p className="text-xs text-[var(--proved)]">
          Report downloaded ({exportResult.format.toUpperCase()}). Integrity hash and signature status are available under Advanced technical details.
        </p>
      )}

      {/* Default claim explanation, counterexample, and assumptions */}
      {claims.length === 0 ? (
        <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-8 text-sm text-[var(--ink-muted)]">
          No claim evidence recorded yet.
        </div>
      ) : (
        <div className="space-y-4">
          {claims.map((claim) => (
            <ClaimPanel
              key={claim.id}
              claim={claim}
              token={token}
              workspaceId={workspaceId}
              showClaimStatus={claims.length > 1}
              onEvidenceLoaded={handleEvidenceLoaded}
            />
          ))}
        </div>
      )}

      {/* Everything technical collapsed cleanly under one disclosure */}
      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)]">
        <button
          type="button"
          onClick={() => setTechOpen((v) => !v)}
          aria-expanded={techOpen}
          className="flex w-full items-center justify-between px-5 py-4 text-left text-sm font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
        >
          <span>Advanced technical details</span>
          <ChevronRight
            className={`h-4 w-4 text-[var(--ink-muted)] transition-transform ${techOpen ? "rotate-90" : ""}`}
            aria-hidden="true"
          />
        </button>

        {techOpen && (
          <div className="space-y-6 border-t border-[var(--line)] px-5 py-5 text-xs">
            {/* Run metadata & alternate export formats */}
            <div className="space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <h4 className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">Run metadata</h4>
                <div className="flex items-center gap-2">
                  {(["json", "csv"] as const).map((fmt) => (
                    <button
                      key={fmt}
                      type="button"
                      disabled={exporting}
                      onClick={() => void handleExport(fmt)}
                      className="inline-flex h-7 items-center gap-1.5 rounded-md border border-[var(--line)] bg-[var(--bg)] px-2.5 font-mono text-[11px] uppercase text-[var(--ink)] hover:border-[var(--ink)] disabled:opacity-60"
                    >
                      <Download className="h-3 w-3" aria-hidden="true" />
                      {fmt}
                    </button>
                  ))}
                </div>
              </div>

              <dl className="divide-y divide-[var(--line)] rounded-lg border border-[var(--line)] bg-[var(--bg)] px-3.5 py-1">
                <MetaRow label="Run ID" value={run.id} copyable />
                <MetaRow label="Run state" value={run.state} />
                <MetaRow label="Result code" value={run.result_status} />
                <MetaRow label="Mode" value={run.local_only ? "local only" : "external mode"} />
                {exportResult && (
                  <>
                    <MetaRow label="Export SHA-256" value={exportResult.sha256} copyable />
                    <MetaRow
                      label="Export signature"
                      value={
                        exportResult.manifest_signature && exportResult.manifest_signature.trim()
                          ? `Signed (${exportResult.manifest_signature.slice(0, 24)}…)`
                          : "Not signed"
                      }
                    />
                  </>
                )}
              </dl>
            </div>

            {/* Per-claim technical metadata, obligations, raw JSON, and lineage */}
            {evidenceList.map((ev) => {
              const evRecord = ev.evidence[0];
              const hasSignature = Boolean(evRecord?.manifest_signature && evRecord.manifest_signature.trim());
              const orderedLineage = [...ev.lineage].sort(
                (a, b) => (LINEAGE_ORDER[a.parent_kind] ?? 99) - (LINEAGE_ORDER[b.parent_kind] ?? 99),
              );
              return (
                <div key={ev.claim.id} className="space-y-5 border-t border-[var(--line)] pt-5">
                  <dl className="divide-y divide-[var(--line)] rounded-lg border border-[var(--line)] bg-[var(--bg)] px-3.5 py-1">
                    <MetaRow label="Checker" value={ev.claim.checker_version} />
                    <MetaRow label="Reason code" value={ev.claim.reason_code} />
                    <MetaRow label="Claim ID" value={ev.claim.id} copyable />
                    <MetaRow label="Contract version" value={`v${ev.claim.contract_version}`} />
                    {ev.contract && (
                      <>
                        <MetaRow label="Contract ID" value={ev.contract.id} copyable />
                        <MetaRow label="Classification" value={ev.contract.classification} />
                        <MetaRow label="Contract SHA-256" value={ev.contract.spec_hash} copyable />
                      </>
                    )}
                    {evRecord && (
                      <>
                        <MetaRow label="Evidence SHA-256" value={evRecord.content_hash} copyable />
                        <MetaRow
                          label="Signature"
                          value={hasSignature ? `Signed (${evRecord.manifest_signature!.slice(0, 24)}…)` : "Not signed"}
                        />
                      </>
                    )}
                  </dl>

                  <div>
                    <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">Obligations & raw JSON</h4>
                    <div className="divide-y divide-[var(--line)] rounded-lg border border-[var(--line)]">
                      {ev.checks.map((chk) => (
                        <div key={chk.id} className="space-y-2 p-3.5">
                          <div className="flex flex-wrap items-center justify-between gap-2">
                            <span className="font-mono font-semibold text-[var(--ink)]">{chk.obligation}</span>
                            <div className="flex items-center gap-2">
                              <span className="tabular-nums font-mono text-[11px] text-[var(--ink-muted)]">{chk.duration_ms} ms</span>
                              <VerificationBadge status={chk.status} />
                            </div>
                          </div>
                          <p className="font-mono text-[11px] text-[var(--ink-secondary)]">{chk.reason_code}</p>
                          {Object.keys(chk.details || {}).length > 0 && (
                            <pre className="whitespace-pre-wrap break-words rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-[11px] leading-relaxed text-[var(--ink)]">
                              {JSON.stringify(chk.details, null, 2)}
                            </pre>
                          )}
                        </div>
                      ))}
                    </div>
                  </div>

                  <div>
                    <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                      {ev.lineage_kind === "run_reference" ? "Run reference (pre-lineage record)" : "Stored lineage"}
                    </h4>
                    {orderedLineage.length === 0 ? (
                      <p className="text-[var(--ink-muted)]">No lineage edges recorded.</p>
                    ) : (
                      <ul className="space-y-1.5 font-mono text-[11px]">
                        {orderedLineage.map((edge, idx) => (
                          <li key={idx} className="flex flex-wrap items-center gap-2 rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 py-2">
                            <span className="text-[var(--ink-muted)]">{edge.parent_kind}</span>
                            <span className="text-[var(--ink)]">{edge.parent_id.slice(0, 8)}</span>
                            <span className="text-[var(--accent)]">→ {edge.relation} →</span>
                            <span className="text-[var(--ink-muted)]">{edge.child_kind}</span>
                            <span className="text-[var(--ink)]">{edge.child_id.slice(0, 8)}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                  </div>
                </div>
              );
            })}

            {/* Run activity */}
            <div className="border-t border-[var(--line)] pt-5">
              <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                Run activity
                {activityState === "ok" && activityEvents.length > 0 ? ` (${activityEvents.length} events)` : ""}
              </h4>
              {activityState === "loading" ? (
                <p className="text-[var(--ink-muted)]">Loading activity…</p>
              ) : activityState === "unavailable" ? (
                <p className="text-[var(--ink-muted)]">Activity history is not available for this run.</p>
              ) : activityState === "error" ? (
                <p className="text-[var(--disproved)]">Couldn&apos;t load run activity.</p>
              ) : activityEvents.length === 0 ? (
                <p className="text-[var(--ink-muted)]">No persisted activity events recorded.</p>
              ) : (
                <ol className="space-y-3 border-l border-[var(--line-strong)] pl-4">
                  {activityEvents.map((e) => (
                    <li key={e.id} className="relative">
                      <span className="absolute -left-[21px] top-1 h-2 w-2 rounded-full bg-[var(--accent)]" />
                      <div className="flex items-center justify-between gap-2 font-mono">
                        <span className="font-semibold text-[var(--ink)]">{e.event}</span>
                        <span className="tabular-nums text-[var(--ink-muted)]">#{e.id}</span>
                      </div>
                      <pre className="mt-1.5 whitespace-pre-wrap break-all rounded-md border border-[var(--line)] bg-[var(--bg)] p-2.5 font-mono text-[10.5px] leading-relaxed text-[var(--ink-secondary)]">
                        {JSON.stringify(e.data, null, 2)}
                      </pre>
                    </li>
                  ))}
                </ol>
              )}
            </div>

            {/* Versioned plan & prior report versions */}
            {run.plan && (
              <div className="border-t border-[var(--line)] pt-5">
                <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                  Execution plan ({run.plan.planner_version})
                </h4>
                <p className="mb-2 break-all font-mono text-[11px] text-[var(--ink-secondary)]">
                  Plan SHA-256: <span className="text-[var(--ink)]">{run.plan.plan_hash}</span>
                </p>
                <ol className="space-y-1 font-mono text-[11px]">
                  {run.plan.steps.map((s) => (
                    <li key={s.step_id} className="rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 py-1.5">
                      <span className="font-semibold text-[var(--ink)]">{s.step_id}</span> · {s.task_type} ({s.timeout_seconds}s / {s.memory_mb}MB)
                    </li>
                  ))}
                </ol>
              </div>
            )}

            <div className="border-t border-[var(--line)] pt-5">
              <h4 className="mb-2 text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                Saved report versions
              </h4>
              {exportsListQuery.isPending ? (
                <p className="text-[var(--ink-muted)]">Loading report versions…</p>
              ) : exportsListQuery.isError ? (
                <p className="text-[var(--ink-muted)]">
                  {exportsListQuery.error instanceof ApiError && exportsListQuery.error.status === 501
                    ? "Report version history is not available in this deployment yet."
                    : "Couldn't load saved report versions."}
                </p>
              ) : exportsListQuery.data.exports.length === 0 ? (
                <p className="text-[var(--ink-muted)]">No exported reports saved yet.</p>
              ) : (
                <ul className="space-y-1.5">
                  {exportsListQuery.data.exports.map((exp) => (
                    <li key={exp.artifact_id} className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-[var(--line)] bg-[var(--bg)] px-3 py-2 font-mono text-[11px]">
                      <span>
                        <strong className="uppercase">{exp.format}</strong> · {exp.sha256.slice(0, 12)}… · {new Date(exp.created_at).toLocaleString()}
                      </span>
                      <button
                        type="button"
                        onClick={() => void handleDownloadVersion(exp)}
                        className="text-[var(--accent)] hover:underline"
                      >
                        Download
                      </button>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          </div>
        )}
      </section>
    </div>
  );
}

export default function RunDetailPage() {
  return (
    <AppShell>
      <Suspense fallback={<p>Loading run…</p>}><RunDetailContent /></Suspense>
    </AppShell>
  );
}
