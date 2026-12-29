"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ArrowLeft, Download, GitBranch, StopCircle } from "lucide-react";
import Link from "next/link";
import { useParams } from "next/navigation";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { RunStateBadge, VerificationBadge } from "@/components/StatusBadge";
import {
  API_BASE,
  apiFetch,
  type ClaimEvidenceResponse,
  type ExportResult,
  type RunSummary,
} from "@/lib/api";
import { useSession } from "@/lib/session";

interface SseEventRow {
  id: string;
  event: string;
  data: Record<string, unknown>;
}

function RunDetailContent() {
  const params = useParams<{ id: string }>();
  const runId = params.id;
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const [sseEvents, setSseEvents] = useState<SseEventRow[]>([]);
  const [exportResult, setExportResult] = useState<ExportResult | null>(null);
  const [exportError, setExportError] = useState<string | null>(null);

  const runQuery = useQuery({
    queryKey: ["run", workspaceId, runId],
    queryFn: () => apiFetch<RunSummary>(`/v1/runs/${runId}`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && runId),
  });

  const claimId = runQuery.data?.claims?.[0]?.id;

  const evidenceQuery = useQuery({
    queryKey: ["evidence", workspaceId, claimId],
    queryFn: () => apiFetch<ClaimEvidenceResponse>(`/v1/claims/${claimId}/evidence`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && claimId),
  });

  // Durable SSE replay fetch with auth headers
  useEffect(() => {
    if (!token || !workspaceId || !runId) return;
    let cancelled = false;
    fetch(`${API_BASE}/v1/runs/${runId}/events`, {
      headers: {
        Authorization: `Bearer ${token}`,
        "X-Workspace-Id": workspaceId,
      },
      cache: "no-store",
    })
      .then((res) => (res.ok ? res.text() : ""))
      .then((text) => {
        if (cancelled || !text) return;
        const parsed: SseEventRow[] = [];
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
        setSseEvents(parsed);
      })
      .catch(() => {
        // SSE optional fallback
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
    try {
      const res = await apiFetch<ExportResult>(`/v1/runs/${runId}/exports`, {
        method: "POST",
        token,
        workspaceId,
        body: { format },
      });
      setExportResult(res);
      // Authorized download via fetch with bearer token
      const dl = await fetch(`${API_BASE}${res.download_url}`, {
        headers: {
          Authorization: `Bearer ${token}`,
          "X-Workspace-Id": workspaceId || "",
        },
      });
      if (!dl.ok) throw new Error(`Download failed (${dl.status})`);
      const blob = await dl.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `axiara-run-${runId.slice(0, 8)}.${format === "markdown" ? "md" : format}`;
      a.click();
      URL.revokeObjectURL(url);
    } catch (err) {
      setExportError(err instanceof Error ? err.message : "Export failed");
    }
  };

  if (runQuery.isLoading) {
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
  const ev = evidenceQuery.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <Link href="/ask" className="inline-flex items-center gap-1 text-xs text-[var(--ink-muted)] hover:text-[var(--ink)]">
            <ArrowLeft className="h-3.5 w-3.5" aria-hidden="true" />
            Ask workspace
          </Link>
          <div className="mt-2 flex flex-wrap items-center gap-3">
            <h1 className="font-mono text-xl font-semibold">Run {run.id.slice(0, 8)}…</h1>
            <RunStateBadge state={run.state} />
            <VerificationBadge status={run.result_status} />
          </div>
          <p className="mt-1 font-mono text-xs text-[var(--ink-muted)]">
            {run.local_only ? "local_only" : "shield_gated"} · contract {run.contract_id.slice(0, 8)}… · repairs {run.repair_cycles_used}/{run.max_repair_cycles}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {(["json", "markdown", "csv"] as const).map((fmt) => (
            <button
              key={fmt}
              type="button"
              onClick={() => handleExport(fmt)}
              className="btn-press inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 font-mono text-xs font-medium uppercase hover:border-[var(--ink)]"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {fmt}
            </button>
          ))}
          {run.state !== "COMPLETED" && run.state !== "CANCELLED" && run.state !== "FAILED" && run.state !== "REJECTED" && (
            <button
              type="button"
              onClick={() => cancelMutation.mutate()}
              className="btn-press inline-flex h-9 items-center gap-1.5 rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3 text-xs font-medium text-[var(--disproved)]"
            >
              <StopCircle className="h-3.5 w-3.5" aria-hidden="true" />
              Cancel
            </button>
          )}
        </div>
      </div>

      {exportError && <p className="text-xs text-[var(--disproved)]">{exportError}</p>}
      {exportResult && (
        <div className="rounded-lg border border-[var(--line)] bg-[var(--surface)] p-4 font-mono text-[11px] text-[var(--ink-secondary)]">
          Exported <strong className="text-[var(--ink)]">{exportResult.format}</strong> · SHA-256{" "}
          <span className="text-[var(--ink)]">{exportResult.sha256.slice(0, 24)}…</span> · Manifest{" "}
          <span className="text-[var(--ink)]">{exportResult.manifest_hash.slice(0, 24)}…</span>
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-12">
        {/* Evidence & Obligations */}
        <div className="min-w-0 space-y-6 lg:col-span-8">
          {ev ? (
            <>
              <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h2 className="text-sm font-semibold">Claim Evidence</h2>
                  {ev.claim.is_stale && (
                    <span className="rounded border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-2 py-0.5 font-mono text-[11px] font-medium text-[var(--disproved)]">
                      STALE — UPSTREAM INVALIDATED
                    </span>
                  )}
                </div>
                <pre className="mt-3 overflow-x-auto rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-xs">
                  {ev.claim.predicate}
                </pre>
                <p className="mt-2 font-mono text-[11px] text-[var(--ink-muted)]">
                  Checker: {ev.claim.checker_version} · Reason: {ev.claim.reason_code}
                </p>

                <h3 className="mt-5 text-xs font-medium uppercase tracking-wider text-[var(--ink-muted)]">Obligations</h3>
                <div className="mt-2 divide-y divide-[var(--line)] rounded-lg border border-[var(--line)]">
                  {ev.checks.map((chk) => (
                    <div key={chk.id} className="space-y-2 p-4">
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-mono text-xs font-semibold">{chk.obligation}</span>
                        <div className="flex items-center gap-2">
                          <span className="tabular-nums font-mono text-[11px] text-[var(--ink-muted)]">
                            {chk.duration_ms} ms
                          </span>
                          <VerificationBadge status={chk.status} />
                        </div>
                      </div>
                      <p className="font-mono text-[11px] text-[var(--ink-secondary)]">{chk.reason_code}</p>
                      {Object.keys(chk.details || {}).length > 0 && (
                        <pre className="overflow-x-auto rounded border border-[var(--line)] bg-[var(--bg)] p-2.5 font-mono text-[11px]">
                          {JSON.stringify(chk.details, null, 2)}
                        </pre>
                      )}
                    </div>
                  ))}
                </div>
              </section>

              <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6">
                <div className="flex items-center gap-2">
                  <GitBranch className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
                  <h2 className="text-sm font-semibold">Lineage & Manifest Signatures</h2>
                </div>
                <ul className="mt-3 space-y-2 font-mono text-xs">
                  {ev.lineage.map((edge, idx) => (
                    <li key={idx} className="flex flex-wrap items-center gap-2 rounded border border-[var(--line)] bg-[var(--bg)] px-3 py-2">
                      <span className="text-[var(--ink-muted)]">{edge.parent_kind}</span>
                      <span>{edge.parent_id.slice(0, 8)}</span>
                      <span className="text-[var(--accent)]">—[{edge.relation}]→</span>
                      <span className="text-[var(--ink-muted)]">{edge.child_kind}</span>
                      <span>{edge.child_id.slice(0, 8)}</span>
                    </li>
                  ))}
                </ul>
                {ev.evidence[0] && (
                  <div className="mt-4 rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-[11px] text-[var(--ink-secondary)]">
                    <p>content_hash: {ev.evidence[0].content_hash}</p>
                    <p className="mt-1 break-all">manifest_signature: {ev.evidence[0].manifest_signature || "none"}</p>
                  </div>
                )}
              </section>
            </>
          ) : (
            <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-8 text-sm text-[var(--ink-muted)]">
              No claim evidence recorded yet. Run state is <strong>{run.state}</strong>
              {run.blocking_reason ? ` (${run.blocking_reason})` : ""}.
            </div>
          )}
        </div>

        {/* Durable SSE Event Timeline */}
        <aside className="min-w-0 lg:col-span-4">
          <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-5">
            <h2 className="text-sm font-semibold">Persisted Event Stream (SSE)</h2>
            <p className="mt-1 text-xs text-[var(--ink-muted)]">Durable monotonic sequence from Axiara Trace outbox.</p>
            {sseEvents.length === 0 ? (
              <p className="mt-4 text-xs text-[var(--ink-muted)]">No events yet.</p>
            ) : (
              <ol className="mt-4 space-y-2.5 border-l border-[var(--line-strong)] pl-4">
                {sseEvents.map((e) => (
                  <li key={e.id} className="relative text-xs">
                    <span className="absolute -left-[21px] top-1 h-2 w-2 rounded-full bg-[var(--accent)]" />
                    <div className="flex items-center justify-between gap-2 font-mono">
                      <span className="font-semibold text-[var(--ink)]">{e.event}</span>
                      <span className="tabular-nums text-[var(--ink-muted)]">#{e.id}</span>
                    </div>
                    <pre className="mt-1 overflow-x-auto rounded bg-[var(--bg)] p-1.5 font-mono text-[10px] text-[var(--ink-secondary)]">
                      {JSON.stringify(e.data)}
                    </pre>
                  </li>
                ))}
              </ol>
            )}
          </div>
        </aside>
      </div>
    </div>
  );
}

export default function RunDetailPage() {
  return (
    <AppShell>
      <RunDetailContent />
    </AppShell>
  );
}
