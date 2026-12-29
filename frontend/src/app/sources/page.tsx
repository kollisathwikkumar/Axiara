"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Database, Upload, X } from "lucide-react";
import { useState } from "react";

import { AppShell } from "@/components/AppShell";
import { apiFetch, type SnapshotItem, type SourceItem } from "@/lib/api";
import { useSession } from "@/lib/session";

const SAMPLE_GHCN_CSV = `station_id,obs_date,element,value,qflag
USW00001,2024-07-15,TMAX,325,
USW00002,2024-07-15,TMAX,290,
USW00003,2024-07-15,TMAX,,
USW00004,2024-07-15,TMAX,490,X`;

function SourcesContent() {
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const [slug, setSlug] = useState("ghcn-sample");
  const [name, setName] = useState("NOAA GHCN-Daily Sample");
  const [connectorId, setConnectorId] = useState<"noaa_ghcn_daily" | "tabular_csv" | "tabular_json">("noaa_ghcn_daily");
  const [csvBody, setCsvBody] = useState(SAMPLE_GHCN_CSV);
  const [selectedSourceId, setSelectedSourceId] = useState<string>("");
  const [lastSnap, setLastSnap] = useState<SnapshotItem | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  const sourcesQuery = useQuery({
    queryKey: ["sources", workspaceId],
    queryFn: () => apiFetch<{ sources: SourceItem[] }>("/v1/sources", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
  });

  const registerMutation = useMutation({
    mutationFn: () =>
      apiFetch<SourceItem>("/v1/sources", {
        method: "POST",
        token,
        workspaceId,
        body: {
          slug: slug.trim().toLowerCase(),
          name: name.trim(),
          connector_id: connectorId,
          owner: "data-team",
          license: "public-domain",
          access_scope: "public",
          origin_kind: "test_synthetic",
        },
      }),
    onSuccess: (s) => {
      setErr(null);
      setSelectedSourceId(s.id);
      setMsg(`Registered source ${s.slug}`);
      queryClient.invalidateQueries({ queryKey: ["sources", workspaceId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Failed to register source"),
  });

  const ingestMutation = useMutation({
    mutationFn: () => {
      const targetId = selectedSourceId || sourcesQuery.data?.sources[0]?.id;
      if (!targetId) throw new Error("Register a source first");
      return apiFetch<SnapshotItem>(`/v1/sources/${targetId}/ingestions`, {
        method: "POST",
        token,
        workspaceId,
        body: { format_kind: "csv", inline_content: csvBody, origin_kind: "test_synthetic" },
      });
    },
    onSuccess: (snap) => {
      setErr(null);
      setLastSnap(snap);
      setMsg(`Ingested snapshot ${snap.id.slice(0, 8)}… (${snap.approval_state})`);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Ingestion failed"),
  });

  const approveMutation = useMutation({
    mutationFn: (decision: "approved" | "rejected") => {
      if (!lastSnap) throw new Error("No snapshot selected");
      return apiFetch<{ id: string; approval_state: string; invalidated: boolean }>(`/v1/snapshots/${lastSnap.id}/approve`, {
        method: "POST",
        token,
        workspaceId,
        body: { decision },
      });
    },
    onSuccess: (res) => {
      setErr(null);
      setLastSnap((prev) => (prev ? { ...prev, approval_state: res.approval_state, invalidated: res.invalidated } : prev));
      setMsg(`Snapshot ${res.id.slice(0, 8)}… marked ${res.approval_state}`);
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Approval failed"),
  });

  const sources = sourcesQuery.data?.sources ?? [];

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Sources & Snapshots</h1>
        <p className="mt-1 text-sm text-[var(--ink-secondary)]">
          Fail-closed data integrity pipeline: Quarantine → Validate → Approve → Immutable Snapshot.
        </p>
      </div>

      {msg && (
        <div className="rounded-md border border-[var(--proved-border)] bg-[var(--proved-bg)] px-4 py-2.5 text-xs text-[var(--proved)]">
          {msg}
        </div>
      )}
      {err && (
        <div className="rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-4 py-2.5 text-xs text-[var(--disproved)]">
          {err}
        </div>
      )}

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">1. Register approved connector</h2>
          </div>
          <div className="grid gap-3 sm:grid-cols-2">
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder="Source name"
              className="h-9 rounded-md border border-[var(--line)] px-3 text-sm"
            />
            <input
              value={slug}
              onChange={(e) => setSlug(e.target.value)}
              placeholder="slug"
              className="h-9 rounded-md border border-[var(--line)] px-3 font-mono text-sm"
            />
          </div>
          <select
            value={connectorId}
            onChange={(e) => setConnectorId(e.target.value as typeof connectorId)}
            className="h-9 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 font-mono text-xs"
          >
            <option value="noaa_ghcn_daily">noaa_ghcn_daily</option>
            <option value="tabular_csv">tabular_csv</option>
            <option value="tabular_json">tabular_json</option>
          </select>
          <button
            type="button"
            disabled={registerMutation.isPending}
            onClick={() => registerMutation.mutate()}
            className="btn-press h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white hover:bg-[var(--ink-hover)]"
          >
            {registerMutation.isPending ? "Registering…" : "Register Source"}
          </button>

          <div className="border-t border-[var(--line)] pt-4">
            <p className="text-xs font-medium text-[var(--ink-muted)]">Registered sources ({sources.length})</p>
            <ul className="mt-2 space-y-1.5">
              {sources.map((s) => (
                <li
                  key={s.id}
                  onClick={() => setSelectedSourceId(s.id)}
                  className={`flex cursor-pointer items-center justify-between rounded border px-3 py-2 text-xs ${
                    selectedSourceId === s.id ? "border-[var(--accent)] bg-[var(--accent-soft)]" : "border-[var(--line)]"
                  }`}
                >
                  <span className="font-medium">{s.name}</span>
                  <span className="font-mono text-[11px] text-[var(--ink-muted)]">{s.connector_id}</span>
                </li>
              ))}
            </ul>
          </div>
        </section>

        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
          <div className="flex items-center gap-2">
            <Upload className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">2. Quarantine & ingest snapshot (labeled test_synthetic)</h2>
          </div>
          <textarea
            rows={6}
            value={csvBody}
            onChange={(e) => setCsvBody(e.target.value)}
            className="w-full rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-xs"
          />
          <button
            type="button"
            disabled={ingestMutation.isPending}
            onClick={() => ingestMutation.mutate()}
            className="btn-press h-9 rounded-md bg-[var(--accent)] px-4 text-xs font-medium text-white hover:bg-[var(--accent-hover)]"
          >
            {ingestMutation.isPending ? "Ingesting…" : "Ingest CSV to Quarantine"}
          </button>

          {lastSnap && (
            <div className="space-y-3 rounded-lg border border-[var(--line)] bg-[var(--bg)] p-4 text-xs">
              <div className="flex items-center justify-between">
                <span className="font-mono font-semibold">{lastSnap.id}</span>
                <span className="rounded border border-[var(--line-strong)] bg-[var(--surface)] px-2 py-0.5 font-mono text-[11px]">
                  {lastSnap.approval_state}
                </span>
              </div>
              <p className="font-mono text-[11px] text-[var(--ink-muted)]">SHA-256: {lastSnap.sha256.slice(0, 32)}…</p>
              <pre className="max-h-40 overflow-auto rounded border border-[var(--line)] bg-[var(--surface)] p-2 font-mono text-[10px]">
                {JSON.stringify(lastSnap.quality_report, null, 2)}
              </pre>
              <div className="flex gap-2">
                <button
                  type="button"
                  onClick={() => approveMutation.mutate("approved")}
                  className="btn-press inline-flex h-8 items-center gap-1 rounded bg-[var(--proved)] px-3 text-xs font-medium text-white"
                >
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                  Approve
                </button>
                <button
                  type="button"
                  onClick={() => approveMutation.mutate("rejected")}
                  className="btn-press inline-flex h-8 items-center gap-1 rounded border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3 text-xs font-medium text-[var(--disproved)]"
                >
                  <X className="h-3.5 w-3.5" aria-hidden="true" />
                  Reject & Invalidate
                </button>
              </div>
            </div>
          )}
        </section>
      </div>
    </div>
  );
}

export default function SourcesPage() {
  return (
    <AppShell>
      <SourcesContent />
    </AppShell>
  );
}
