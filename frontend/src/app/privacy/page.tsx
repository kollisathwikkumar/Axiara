"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import { apiFetch, type AuditEventItem, type PrivacyDecisionItem, type PrivacyPolicy } from "@/lib/api";
import { useSession } from "@/lib/session";

function PrivacyContent() {
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const policyQuery = useQuery({
    queryKey: ["privacy-policy", workspaceId],
    queryFn: () => apiFetch<PrivacyPolicy>("/v1/privacy/policy", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
  });

  const decisionsQuery = useQuery({
    queryKey: ["privacy-decisions", workspaceId],
    queryFn: () => apiFetch<{ decisions: PrivacyDecisionItem[] }>("/v1/privacy/decisions", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
  });

  const auditQuery = useQuery({
    queryKey: ["audit-events", workspaceId],
    queryFn: () => apiFetch<{ events: AuditEventItem[] }>("/v1/audit-events", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
  });

  const [allowExt, setAllowExt] = useState(false);
  const [allowMath, setAllowMath] = useState(false);
  const [allowSql, setAllowSql] = useState(false);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);

  useEffect(() => {
    if (policyQuery.data) {
      setAllowExt(policyQuery.data.allow_external_inference);
      setAllowMath(policyQuery.data.allow_exact_math_coefficients);
      setAllowSql(policyQuery.data.allow_abstract_sql_schema);
    }
  }, [policyQuery.data]);

  const updateMutation = useMutation({
    mutationFn: () =>
      apiFetch<PrivacyPolicy>("/v1/privacy/policy", {
        method: "PUT",
        token,
        workspaceId,
        body: {
          allow_external_inference: allowExt,
          allowed_classifications: ["public"],
          allow_exact_math_coefficients: allowMath,
          allow_abstract_sql_schema: allowSql,
          retention_days: policyQuery.data?.retention_days ?? 365,
        },
      }),
    onSuccess: (p) => {
      setSavedMsg(`Saved Privacy Policy v${p.version}`);
      queryClient.invalidateQueries({ queryKey: ["privacy-policy", workspaceId] });
      queryClient.invalidateQueries({ queryKey: ["audit-events", workspaceId] });
    },
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Axiara Shield & Audit Trail</h1>
        <p className="mt-1 text-sm text-[var(--ink-secondary)]">
          Manage default-deny outbound privacy policy and inspect payload-free decisions and redacted audit events.
        </p>
      </div>

      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
        <div className="flex items-center justify-between">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">Workspace Privacy Policy (v{policyQuery.data?.version ?? 1})</h2>
          </div>
          {savedMsg && <span className="font-mono text-xs text-[var(--proved)]">{savedMsg}</span>}
        </div>

        <div className="space-y-2.5 text-sm">
          <label className="flex cursor-pointer items-center gap-2.5">
            <input type="checkbox" checked={allowExt} onChange={(e) => setAllowExt(e.target.checked)} className="h-4 w-4" />
            <span>Allow external inference to DeepSeek gateway (approved public projections only)</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2.5">
            <input type="checkbox" checked={allowMath} onChange={(e) => setAllowMath(e.target.checked)} className="h-4 w-4" />
            <span>Allow exact public math coefficients</span>
          </label>
          <label className="flex cursor-pointer items-center gap-2.5">
            <input type="checkbox" checked={allowSql} onChange={(e) => setAllowSql(e.target.checked)} className="h-4 w-4" />
            <span>Allow abstract aliased SQL column schemas (col_0, col_1…)</span>
          </label>
        </div>

        <button
          type="button"
          disabled={updateMutation.isPending}
          onClick={() => updateMutation.mutate()}
          className="btn-press h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white hover:bg-[var(--ink-hover)]"
        >
          {updateMutation.isPending ? "Saving…" : "Save New Policy Version"}
        </button>
      </section>

      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)]">
          <div className="border-b border-[var(--line)] px-5 py-3.5">
            <h2 className="text-sm font-semibold">Shield Decisions (payload-free)</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-[var(--line)] bg-[var(--bg)] text-[11px] uppercase tracking-wider text-[var(--ink-muted)]">
                <tr>
                  <th className="px-4 py-2.5">Decision</th>
                  <th className="px-4 py-2.5">Class</th>
                  <th className="px-4 py-2.5">Reasons</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--line)] font-mono">
                {(decisionsQuery.data?.decisions ?? []).map((d) => (
                  <tr key={d.id}>
                    <td className="px-4 py-2.5 font-semibold">{d.decision}</td>
                    <td className="px-4 py-2.5 text-[var(--ink-secondary)]">{d.classification}</td>
                    <td className="px-4 py-2.5 text-[var(--ink-muted)]">{d.reason_codes.join(", ")}</td>
                  </tr>
                ))}
                {(decisionsQuery.data?.decisions ?? []).length === 0 && (
                  <tr>
                    <td colSpan={3} className="px-4 py-6 text-center font-sans text-[var(--ink-muted)]">
                      No privacy decisions recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)]">
          <div className="border-b border-[var(--line)] px-5 py-3.5">
            <h2 className="text-sm font-semibold">Redacted Audit Events</h2>
          </div>
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left text-xs">
              <thead className="border-b border-[var(--line)] bg-[var(--bg)] text-[11px] uppercase tracking-wider text-[var(--ink-muted)]">
                <tr>
                  <th className="px-4 py-2.5">Action</th>
                  <th className="px-4 py-2.5">Actor</th>
                  <th className="px-4 py-2.5">Time</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-[var(--line)] font-mono">
                {(auditQuery.data?.events ?? []).map((e) => (
                  <tr key={e.id}>
                    <td className="px-4 py-2.5 font-medium">{e.action}</td>
                    <td className="px-4 py-2.5 text-[var(--ink-secondary)]">{e.actor_id}</td>
                    <td className="tabular-nums px-4 py-2.5 text-[var(--ink-muted)]">
                      {new Date(e.created_at).toLocaleTimeString()}
                    </td>
                  </tr>
                ))}
                {(auditQuery.data?.events ?? []).length === 0 && (
                  <tr>
                    <td colSpan={3} className="px-4 py-6 text-center font-sans text-[var(--ink-muted)]">
                      No audit events recorded yet.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  );
}

export default function PrivacyPage() {
  return (
    <AppShell>
      <PrivacyContent />
    </AppShell>
  );
}
