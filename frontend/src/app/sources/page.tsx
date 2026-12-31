"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Database, FlaskConical, Upload, X } from "lucide-react";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { ApiError, apiFetch, type SnapshotItem, type SourceItem } from "@/lib/api";
import { useSession } from "@/lib/session";

const SAMPLE_GHCN_CSV = `station_id,obs_date,element,value,qflag
USW00001,2024-07-15,TMAX,325,
USW00002,2024-07-15,TMAX,290,
USW00003,2024-07-15,TMAX,,
USW00004,2024-07-15,TMAX,490,X`;

const noRetryOnAuthOrUnimplemented = (failureCount: number, error: unknown) => {
  if (error instanceof ApiError && (error.status === 403 || error.status === 404 || error.status === 501)) {
    return false;
  }
  return failureCount < 1;
};

function SourcesContent() {
  const queryClient = useQueryClient();
  const { token, workspaceId, workspaces } = useSession();
  const workspaceName = workspaces.find((w) => w.id === workspaceId)?.name ?? workspaceId ?? "Active workspace";

  const [slug, setSlug] = useState("");
  const [name, setName] = useState("");
  const [owner, setOwner] = useState("");
  const [license, setLicense] = useState("");
  const [accessScope, setAccessScope] = useState<"public" | "internal" | "confidential" | "restricted">("internal");
  const [originKind, setOriginKind] = useState<"production" | "test_synthetic">("production");
  const [connectorId, setConnectorId] = useState<"noaa_ghcn_daily" | "tabular_csv" | "tabular_json">("tabular_csv");

  const [selectedSourceId, setSelectedSourceId] = useState<string>("");
  const [csvBody, setCsvBody] = useState("");
  const [uploadOriginKind, setUploadOriginKind] = useState<"production" | "test_synthetic">("production");
  const [selectedSnapId, setSelectedSnapId] = useState<string>("");
  const [msg, setMsg] = useState<string | null>(null);
  const [err, setErr] = useState<string | null>(null);

  useEffect(() => {
    setSelectedSourceId("");
    setSelectedSnapId("");
    setMsg(null);
    setErr(null);
  }, [workspaceId]);

  const sourcesQuery = useQuery({
    queryKey: ["sources", workspaceId],
    queryFn: () => apiFetch<{ sources: SourceItem[] }>("/v1/sources", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
    retry: noRetryOnAuthOrUnimplemented,
  });

  const snapshotsQuery = useQuery({
    queryKey: ["source-snapshots", workspaceId, selectedSourceId],
    queryFn: () => apiFetch<{ snapshots: SnapshotItem[] }>(`/v1/sources/${selectedSourceId}/snapshots`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId && selectedSourceId),
    retry: noRetryOnAuthOrUnimplemented,
  });

  const unavailable = sourcesQuery.isError && sourcesQuery.error instanceof ApiError && sourcesQuery.error.status === 501;
  const forbidden = sourcesQuery.isError && sourcesQuery.error instanceof ApiError && sourcesQuery.error.status === 403;

  const sources = sourcesQuery.data?.sources ?? [];
  const selectedSource = sources.find((s) => s.id === selectedSourceId) ?? null;
  const snapshots = snapshotsQuery.data?.snapshots ?? [];
  const activeSnap = snapshots.find((s) => s.id === selectedSnapId) ?? snapshots[0] ?? null;

  useEffect(() => {
    if (selectedSource) {
      setUploadOriginKind(selectedSource.origin_kind === "test_synthetic" ? "test_synthetic" : "production");
    }
  }, [selectedSource]);

  const registerMutation = useMutation({
    mutationFn: () => {
      if (!name.trim() || !slug.trim() || !owner.trim() || !license.trim()) {
        throw new Error("Name, slug, owner, and license/usage rights are required.");
      }
      return apiFetch<SourceItem>("/v1/sources", {
        method: "POST",
        token,
        workspaceId,
        body: {
          slug: slug.trim().toLowerCase(),
          name: name.trim(),
          connector_id: connectorId,
          owner: owner.trim(),
          license: license.trim(),
          access_scope: accessScope,
          origin_kind: originKind,
        },
      });
    },
    onSuccess: (s) => {
      setErr(null);
      setSelectedSourceId(s.id);
      setMsg(`Registered source ${s.name} (${s.origin_kind}).`);
      queryClient.invalidateQueries({ queryKey: ["sources", workspaceId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Failed to register source"),
  });

  const ingestMutation = useMutation({
    mutationFn: () => {
      if (!selectedSource) throw new Error("Select a destination source in Step 1 before uploading.");
      if (!csvBody.trim()) throw new Error("Paste data or choose a file before uploading.");
      const formatKind = selectedSource.connector_id === "tabular_json" ? "json" : "csv";
      return apiFetch<SnapshotItem>(`/v1/sources/${selectedSource.id}/ingestions`, {
        method: "POST",
        token,
        workspaceId,
        body: { format_kind: formatKind, inline_content: csvBody, origin_kind: uploadOriginKind },
      });
    },
    onSuccess: (snap) => {
      setErr(null);
      setSelectedSnapId(snap.id);
      setMsg(`Ingested snapshot ${snap.id.slice(0, 8)}… (${snap.approval_state}).`);
      queryClient.invalidateQueries({ queryKey: ["source-snapshots", workspaceId, selectedSourceId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Ingestion failed"),
  });

  const approveMutation = useMutation({
    mutationFn: (decision: "approved" | "rejected") => {
      if (!activeSnap) throw new Error("No snapshot selected.");
      return apiFetch<{ id: string; approval_state: string; invalidated: boolean }>(
        `/v1/snapshots/${activeSnap.id}/approve`,
        {
          method: "POST",
          token,
          workspaceId,
          body: { decision },
        },
      );
    },
    onSuccess: (res) => {
      setErr(null);
      setMsg(`Snapshot ${res.id.slice(0, 8)}… marked ${res.approval_state}.`);
      queryClient.invalidateQueries({ queryKey: ["source-snapshots", workspaceId, selectedSourceId] });
    },
    onError: (e) => setErr(e instanceof Error ? e.message : "Approval failed"),
  });

  const loadSamplePreset = () => {
    setName("Synthetic GHCN Sample");
    setSlug("ghcn-sample");
    setOwner("demo-sample");
    setLicense("synthetic-demo");
    setAccessScope("internal");
    setOriginKind("test_synthetic");
    setConnectorId("noaa_ghcn_daily");
    setCsvBody(SAMPLE_GHCN_CSV);
    setUploadOriginKind("test_synthetic");
  };

  const MAX_SOURCE_FILE_BYTES = 10_000_000;

  const handleFileUpload = (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (file.size > MAX_SOURCE_FILE_BYTES) {
      setErr("File exceeds the 10 MB inline upload limit. Split the file or use an approved connector URL.");
      e.target.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => setCsvBody(String(reader.result || ""));
    reader.onerror = () => setErr("Could not read the selected file. Please try again.");
    reader.readAsText(file);
    e.target.value = "";
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Your data sources</h1>
        <p className="mt-1 text-sm text-[var(--ink-secondary)]">
          Add data you want to check, then review and approve a version before using it in a verification.
        </p>
        <div className="mt-4 flex flex-wrap gap-x-6 gap-y-2 border-y border-[var(--line)] py-3 text-xs text-[var(--ink-secondary)]" aria-label="Data preparation steps">
          <span><strong className="text-[var(--accent)]">01</strong> Choose a source</span><span><strong className="text-[var(--accent)]">02</strong> Add data</span><span><strong className="text-[var(--accent)]">03</strong> Review &amp; approve</span>
        </div>
      </div>

      {unavailable && (
        <div className="rounded-xl border border-[var(--unknown-border)] bg-[var(--unknown-bg)] px-5 py-4 text-sm text-[var(--unknown)]">
          <strong>Data sources are not available right now.</strong> Ask your workspace administrator to enable the sources service. You can still use algebra verification.
        </div>
      )}
      {forbidden && (
        <div className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-5 py-4 text-sm text-[var(--disproved)]">
          You don&apos;t have access to manage sources in this workspace.
        </div>
      )}
      {sourcesQuery.isError && !unavailable && !forbidden && (
        <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-5 py-4 text-sm text-[var(--disproved)]">
          <span>Couldn&apos;t load sources. Try again.</span>
          <button
            type="button"
            onClick={() => void sourcesQuery.refetch()}
            className="rounded border border-[var(--disproved-border)] bg-[var(--surface)] px-3 py-1 text-xs font-medium"
          >
            Retry
          </button>
        </div>
      )}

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

      {!unavailable && !forbidden && <>
      {/* Step 1: Choose or create a source */}
      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="flex items-center gap-2">
            <Database className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">1. Choose or create a source</h2>
          </div>
          <button
            type="button"
            disabled={unavailable || forbidden}
            onClick={loadSamplePreset}
            className="inline-flex h-8 items-center gap-1.5 rounded-md border border-[var(--line-strong)] px-3 text-xs font-medium hover:bg-[var(--bg)] disabled:opacity-50"
          >
            <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />
            Try with sample data
          </button>
        </div>

        <div className={`grid gap-6 ${sources.length ? "lg:grid-cols-2" : ""}`}>
          {(sources.length > 0 || sourcesQuery.isPending) && <fieldset className="space-y-2" disabled={sourcesQuery.isPending || unavailable || forbidden}>
            <legend className="text-xs font-medium text-[var(--ink-secondary)]">
              Your sources ({sources.length})
            </legend>
            {sourcesQuery.isPending ? (
              <p className="text-xs text-[var(--ink-muted)]">Loading sources…</p>
            ) : sources.length === 0 ? (
              <p className="text-xs text-[var(--ink-muted)]">No sources registered yet. Create one to continue.</p>
            ) : (
              <div className="space-y-2">
                {sources.map((s) => (
                  <label
                    key={s.id}
                    className={`flex cursor-pointer items-start gap-2.5 rounded-md border p-3 text-xs ${
                      selectedSourceId === s.id
                        ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                        : "border-[var(--line)] hover:border-[var(--line-strong)]"
                    }`}
                  >
                    <input
                      type="radio"
                      name="destination-source"
                      value={s.id}
                      checked={selectedSourceId === s.id}
                      onChange={() => {
                        setSelectedSourceId(s.id);
                        setSelectedSnapId("");
                      }}
                      className="mt-0.5"
                    />
                    <div className="min-w-0 flex-1 space-y-0.5">
                      <p className="font-semibold text-[var(--ink)]">{s.name}</p>
                      <p className="font-mono text-[11px] text-[var(--ink-muted)]">
                        {s.connector_id} · {s.access_scope ?? "unspecified"} · {s.origin_kind === "test_synthetic" ? "synthetic sample" : "production / real"} · {s.trust_state}
                      </p>
                    </div>
                  </label>
                ))}
              </div>
            )}
          </fieldset>}

          <fieldset disabled={unavailable || forbidden || registerMutation.isPending} className={`space-y-3 ${sources.length ? "border-t border-[var(--line)] pt-4 lg:border-l lg:border-t-0 lg:pl-6 lg:pt-0" : "max-w-2xl"}`}>
            <legend className="text-xs font-medium text-[var(--ink-secondary)]">Create a source</legend>
            <div className="grid gap-3 sm:grid-cols-2">
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">Source name</span>
                <input
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  placeholder="e.g. Regional Weather Observations"
                  className="h-9 w-full rounded-md border border-[var(--line)] px-3 text-sm"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">Short ID</span>
                <input
                  value={slug}
                  onChange={(e) => setSlug(e.target.value)}
                  placeholder="e.g. regional-weather"
                  className="h-9 w-full rounded-md border border-[var(--line)] px-3 font-mono text-sm"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">Owner / steward</span>
                <input
                  value={owner}
                  onChange={(e) => setOwner(e.target.value)}
                  placeholder="e.g. climate-team"
                  className="h-9 w-full rounded-md border border-[var(--line)] px-3 text-sm"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">License / usage rights</span>
                <input
                  value={license}
                  onChange={(e) => setLicense(e.target.value)}
                  placeholder="e.g. internal-only or CC-BY-4.0"
                  className="h-9 w-full rounded-md border border-[var(--line)] px-3 text-sm"
                />
              </label>
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">Data format</span>
                <select
                  value={connectorId}
                  onChange={(e) => setConnectorId(e.target.value as typeof connectorId)}
                  className="h-9 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 font-mono text-xs"
                >
                  <option value="tabular_csv">CSV file</option>
                  <option value="tabular_json">JSON file</option>
                  <option value="noaa_ghcn_daily">Weather observations (GHCN)</option>
                </select>
              </label>
              <label className="space-y-1 text-xs">
                <span className="font-medium text-[var(--ink-secondary)]">Classification</span>
                <select
                  value={accessScope}
                  onChange={(e) => setAccessScope(e.target.value as typeof accessScope)}
                  className="h-9 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-xs"
                >
                  <option value="internal">Internal</option>
                  <option value="confidential">Confidential</option>
                  <option value="restricted">Restricted</option>
                  <option value="public">Public</option>
                </select>
              </label>
            </div>
            <label className="block space-y-1 text-xs">
              <span className="font-medium text-[var(--ink-secondary)]">Data origin</span>
              <select
                value={originKind}
                onChange={(e) => setOriginKind(e.target.value as typeof originKind)}
                className="h-9 w-full rounded-md border border-[var(--line)] bg-[var(--surface)] px-3 text-xs"
              >
                <option value="production">Real / production data</option>
                <option value="test_synthetic">Synthetic / demonstration sample</option>
              </select>
            </label>
            <button
              type="button"
              disabled={registerMutation.isPending}
              onClick={() => registerMutation.mutate()}
              className="btn-press h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white hover:bg-[var(--ink-hover)] disabled:opacity-50"
            >
              {registerMutation.isPending ? "Registering…" : "Create source"}
            </button>
          </fieldset>
        </div>
      </section>

      {/* Step 2: Add data */}
      {selectedSource && <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
        <div className="flex items-center gap-2">
          <Upload className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
          <h2 className="text-sm font-semibold">2. Add data</h2>
        </div>

        {selectedSource ? (
          <div className="rounded-md border border-[var(--line)] bg-[var(--bg)] px-4 py-2.5 text-xs text-[var(--ink-secondary)]">
            <strong className="text-[var(--ink)]">Uploading to:</strong> {selectedSource.name} · Connector:{" "}
            <span className="font-mono">{selectedSource.connector_id}</span> · Classification:{" "}
            <span className="font-mono">{selectedSource.access_scope ?? "unspecified"}</span> · Workspace: {workspaceName}
          </div>
        ) : (
          <div className="rounded-md border border-[var(--unknown-border)] bg-[var(--unknown-bg)] px-4 py-2.5 text-xs text-[var(--unknown)]">
            Select a destination source in Step 1 before uploading. Axiara never silently falls back to the first source.
          </div>
        )}

        <div className="flex flex-wrap items-center gap-3 text-xs">
          <label className="inline-flex h-8 cursor-pointer items-center gap-1.5 rounded-md border border-[var(--line-strong)] px-3 font-medium hover:bg-[var(--bg)]">
            <span>Choose file</span>
            <input type="file" accept=".csv,.json,.txt" className="sr-only" onChange={handleFileUpload} disabled={!selectedSource || unavailable} />
          </label>
          <label className="inline-flex items-center gap-2">
            <span className="text-[var(--ink-secondary)]">Data origin</span>
            <select
              value={uploadOriginKind}
              onChange={(e) => setUploadOriginKind(e.target.value as typeof uploadOriginKind)}
              disabled={!selectedSource || unavailable}
              className="h-8 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 text-xs"
            >
              <option value="production">Real / production</option>
              <option value="test_synthetic">Synthetic / sample</option>
            </select>
          </label>
        </div>

        <label className="block space-y-1 text-xs">
          <span className="font-medium text-[var(--ink-secondary)]">Or paste CSV or JSON data</span>
          <textarea
            rows={6}
            value={csvBody}
            onChange={(e) => setCsvBody(e.target.value)}
            disabled={!selectedSource || unavailable}
            placeholder="Paste tabular data here or click Try with sample data in Step 1…"
            className="w-full rounded-md border border-[var(--line)] bg-[var(--bg)] p-3 font-mono text-xs disabled:opacity-60"
          />
        </label>

        <button
          type="button"
          disabled={!selectedSource || !csvBody.trim() || unavailable || forbidden || ingestMutation.isPending}
          onClick={() => ingestMutation.mutate()}
          className="btn-press h-9 rounded-md bg-[var(--accent)] px-4 text-xs font-medium text-white hover:bg-[var(--accent-hover)] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {ingestMutation.isPending ? "Ingesting…" : "Upload for review"}
        </button>
      </section>

      }

      {/* Steps 3 & 4: Review quality & Approve or reject */}
      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
        <h2 className="text-sm font-semibold">3. Review and approve</h2>
        <p className="text-xs text-[var(--ink-muted)]">Each upload creates a fixed version of your data. Review its quality before making it available for checks.</p>

        {!selectedSource ? (
          <p className="text-xs text-[var(--ink-muted)]">Choose a source to see its uploaded versions and quality checks.</p>
        ) : snapshotsQuery.isPending ? (
          <p className="text-xs text-[var(--ink-muted)]">Loading snapshots…</p>
        ) : snapshotsQuery.isError ? (
          <p className="text-xs text-[var(--disproved)]">Couldn&apos;t load snapshot history for this source.</p>
        ) : snapshots.length === 0 ? (
          <p className="text-xs text-[var(--ink-muted)]">No snapshots ingested for this source yet.</p>
        ) : (
          <div className="grid gap-6 lg:grid-cols-12">
            <ul className="space-y-2 lg:col-span-4">
              {snapshots.map((snap) => (
                <li key={snap.id}>
                  <button
                    type="button"
                    onClick={() => setSelectedSnapId(snap.id)}
                    className={`w-full rounded-md border px-3 py-2 text-left text-xs ${
                      activeSnap?.id === snap.id
                        ? "border-[var(--accent)] bg-[var(--accent-soft)]"
                        : "border-[var(--line)] hover:border-[var(--line-strong)]"
                    }`}
                  >
                    <p className="font-mono font-semibold">{snap.id.slice(0, 8)}…</p>
                    <p className="text-[11px] text-[var(--ink-muted)]">
                      {snap.row_count} rows · {snap.approval_state} · {snap.origin_kind === "test_synthetic" ? "synthetic" : "real"}
                    </p>
                  </button>
                </li>
              ))}
            </ul>

            {activeSnap && (
              <div className="space-y-4 rounded-lg border border-[var(--line)] bg-[var(--bg)] p-4 text-xs lg:col-span-8">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-mono font-semibold">{activeSnap.id}</span>
                  <span className="rounded border border-[var(--line-strong)] bg-[var(--surface)] px-2 py-0.5 font-mono text-[11px]">
                    {activeSnap.approval_state}
                  </span>
                </div>

                <dl className="grid gap-2 sm:grid-cols-2">
                  <div>
                    <dt className="text-[var(--ink-muted)]">Rows received</dt>
                    <dd className="font-semibold">{activeSnap.quality_report.row_count}</dd>
                  </div>
                  <div>
                    <dt className="text-[var(--ink-muted)]">Origin</dt>
                    <dd className="font-semibold">
                      {activeSnap.origin_kind === "test_synthetic" ? "Synthetic / sample data" : "Real / production data"}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--ink-muted)]">Duplicate / conflicting keys</dt>
                    <dd className="font-semibold">
                      {activeSnap.quality_report.duplicate_key_count} duplicate(s){activeSnap.quality_report.has_conflicts ? " (conflicts detected)" : ""}
                    </dd>
                  </div>
                  <div>
                    <dt className="text-[var(--ink-muted)]">Anomalies / strict check</dt>
                    <dd className="font-semibold">
                      {activeSnap.quality_report.anomaly_count} anomaly/ies · {activeSnap.quality_report.passed_strict_checks ? "Passed strict checks" : "Needs review"}
                    </dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="text-[var(--ink-muted)]">Missing required fields</dt>
                    <dd className="font-mono">
                      {Object.entries(activeSnap.quality_report.missing_counts || {})
                        .map(([k, v]) => `${k}: ${v}`)
                        .join(", ") || "none"}
                    </dd>
                  </div>
                  <div className="sm:col-span-2">
                    <dt className="text-[var(--ink-muted)]">SHA-256</dt>
                    <dd className="break-all font-mono text-[11px]">{activeSnap.sha256}</dd>
                  </div>
                </dl>

                <details className="rounded border border-[var(--line)] bg-[var(--surface)] p-2">
                  <summary className="cursor-pointer font-medium text-[var(--ink-secondary)]">Raw quality report JSON</summary>
                  <pre className="mt-2 max-h-48 overflow-auto font-mono text-[10px]">
                    {JSON.stringify(activeSnap.quality_report, null, 2)}
                  </pre>
                </details>

                <p className="text-[11px] text-[var(--ink-muted)]">
                  Approving marks this immutable snapshot eligible for verification contracts. Rejecting invalidates it and flags any downstream claims as stale.
                </p>

                <div className="flex flex-wrap gap-2">
                  <button
                    type="button"
                    disabled={approveMutation.isPending}
                    onClick={() => approveMutation.mutate("approved")}
                    className="btn-press inline-flex h-8 items-center gap-1 rounded bg-[var(--proved)] px-3 text-xs font-medium text-white disabled:opacity-50"
                  >
                    <Check className="h-3.5 w-3.5" aria-hidden="true" />
                    Approve snapshot
                  </button>
                  <button
                    type="button"
                    disabled={approveMutation.isPending}
                    onClick={() => approveMutation.mutate("rejected")}
                    className="btn-press inline-flex h-8 items-center gap-1 rounded border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3 text-xs font-medium text-[var(--disproved)] disabled:opacity-50"
                  >
                    <X className="h-3.5 w-3.5" aria-hidden="true" />
                    Reject &amp; invalidate
                  </button>
                </div>
              </div>
            )}
          </div>
        )}
      </section>
      </>}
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
