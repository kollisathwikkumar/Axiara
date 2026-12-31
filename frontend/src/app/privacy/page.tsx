"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ShieldCheck } from "lucide-react";
import { useEffect, useState } from "react";

import { AppShell } from "@/components/AppShell";
import {
  ApiError,
  apiFetch,
  type MembershipItem,
  type PrivacyPolicy,
} from "@/lib/api";
import { useSession } from "@/lib/session";

function describeQueryError(error: unknown, kind: "audit" | "decisions" | "policy" | "llm"): string {
  if (error instanceof ApiError) {
    if (error.status === 501) {
      if (kind === "audit") return "Audit history is not available in this deployment.";
      if (kind === "decisions") return "Shield decision history is not available in this deployment.";
      if (kind === "policy") return "Policy management is not available in this deployment.";
      return "LLM status is not available in this deployment.";
    }
    if (error.status === 403) {
      if (kind === "audit") return "You don't have access to this activity.";
      if (kind === "decisions") return "You don't have access to Shield decisions.";
      if (kind === "policy") return "You don't have permission to view this workspace policy.";
      return "LLM status is restricted to workspace owners and admins.";
    }
  }
  if (kind === "audit" || kind === "decisions") return "Couldn't load activity. Try again.";
  if (kind === "policy") return "Couldn't load policy. Try again.";
  return "Connection status unavailable.";
}

const noRetryOnAuthOrUnimplemented = (failureCount: number, error: unknown) => {
  if (error instanceof ApiError && (error.status === 403 || error.status === 404 || error.status === 501)) {
    return false;
  }
  return failureCount < 1;
};

function PrivacyContent() {
  const queryClient = useQueryClient();
  const { token, workspaceId } = useSession();

  const llmQuery = useQuery({
    queryKey: ["llm-config", workspaceId],
    queryFn: () =>
      apiFetch<{ provider: string; configured: boolean; model: string }>("/v1/llm/config", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
    retry: noRetryOnAuthOrUnimplemented,
  });

  const policyQuery = useQuery({
    queryKey: ["privacy-policy", workspaceId],
    queryFn: () => apiFetch<PrivacyPolicy>("/v1/privacy/policy", { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
    retry: noRetryOnAuthOrUnimplemented,
  });

  const membershipsQuery = useQuery({
    queryKey: ["memberships", workspaceId],
    queryFn: () => apiFetch<{ memberships: MembershipItem[] }>(`/v1/workspaces/${workspaceId}/memberships`, { token, workspaceId }),
    enabled: Boolean(token && workspaceId),
    retry: noRetryOnAuthOrUnimplemented,
  });

  const [newMemberUserId, setNewMemberUserId] = useState("");
  const [newMemberEmail, setNewMemberEmail] = useState("");
  const [newMemberRole, setNewMemberRole] = useState<"admin" | "reviewer" | "analyst" | "viewer">("analyst");
  const [memberError, setMemberError] = useState<string | null>(null);

  const upsertMemberMutation = useMutation({
    mutationFn: () =>
      apiFetch(`/v1/workspaces/${workspaceId}/memberships`, {
        method: "POST",
        token,
        workspaceId,
        body: {
          user_id: newMemberUserId.trim(),
          email: newMemberEmail.trim() || undefined,
          role: newMemberRole,
        },
      }),
    onSuccess: () => {
      setNewMemberUserId("");
      setNewMemberEmail("");
      setMemberError(null);
      void queryClient.invalidateQueries({ queryKey: ["memberships", workspaceId] });
      void queryClient.invalidateQueries({ queryKey: ["audit-events", workspaceId] });
    },
    onError: (e) => setMemberError(e instanceof Error ? e.message : "Failed to update membership."),
  });

  const revokeMemberMutation = useMutation({
    mutationFn: (targetUserId: string) =>
      apiFetch(`/v1/workspaces/${workspaceId}/memberships/${encodeURIComponent(targetUserId)}`, {
        method: "DELETE",
        token,
        workspaceId,
      }),
    onSuccess: () => {
      setMemberError(null);
      void queryClient.invalidateQueries({ queryKey: ["memberships", workspaceId] });
      void queryClient.invalidateQueries({ queryKey: ["audit-events", workspaceId] });
    },
    onError: (e) => setMemberError(e instanceof Error ? e.message : "Failed to revoke membership."),
  });

  const [loadedWorkspaceId, setLoadedWorkspaceId] = useState<string | null>(null);
  const [allowExt, setAllowExt] = useState(false);
  const [allowChat, setAllowChat] = useState(false);
  const [allowMath, setAllowMath] = useState(false);
  const [allowSql, setAllowSql] = useState(false);
  const [allowedClasses, setAllowedClasses] = useState<string[]>(["public"]);
  const [retentionDays, setRetentionDays] = useState(365);
  const [savedMsg, setSavedMsg] = useState<string | null>(null);
  const [saveError, setSaveError] = useState<string | null>(null);

  // Reset form immediately whenever the active workspace changes so prior workspace values never linger.
  useEffect(() => {
    setLoadedWorkspaceId(null);
    setAllowExt(false);
    setAllowChat(false);
    setAllowMath(false);
    setAllowSql(false);
    setAllowedClasses(["public"]);
    setRetentionDays(365);
    setSavedMsg(null);
    setSaveError(null);
  }, [workspaceId]);

  useEffect(() => {
    if (policyQuery.isSuccess && policyQuery.data && workspaceId) {
      setAllowExt(policyQuery.data.allow_external_inference);
      setAllowChat(policyQuery.data.allow_public_chat);
      setAllowMath(policyQuery.data.allow_exact_math_coefficients);
      setAllowSql(policyQuery.data.allow_abstract_sql_schema);
      setAllowedClasses(policyQuery.data.allowed_classifications?.length ? policyQuery.data.allowed_classifications : ["public"]);
      setRetentionDays(policyQuery.data.retention_days ?? 365);
      setLoadedWorkspaceId(workspaceId);
    }
  }, [policyQuery.isSuccess, policyQuery.data, policyQuery.dataUpdatedAt, workspaceId]);

  const policyReady = Boolean(workspaceId && policyQuery.isSuccess && policyQuery.data && loadedWorkspaceId === workspaceId);
  const isDirty =
    policyReady &&
    policyQuery.data != null &&
    (allowExt !== policyQuery.data.allow_external_inference ||
      allowChat !== policyQuery.data.allow_public_chat ||
      allowMath !== policyQuery.data.allow_exact_math_coefficients ||
      allowSql !== policyQuery.data.allow_abstract_sql_schema ||
      retentionDays !== (policyQuery.data.retention_days ?? 365));

  const updateMutation = useMutation({
    mutationFn: () => {
      if (!policyReady || !policyQuery.data) {
        throw new Error("Wait for the workspace policy to finish loading before saving.");
      }
      return apiFetch<PrivacyPolicy>("/v1/privacy/policy", {
        method: "PUT",
        token,
        workspaceId,
        body: {
          allow_external_inference: allowExt,
          allow_public_chat: allowChat,
          allowed_classifications: allowedClasses,
          allow_exact_math_coefficients: allowMath,
          allow_abstract_sql_schema: allowSql,
          retention_days: Math.max(1, Math.min(3650, Math.round(retentionDays) || 365)),
        },
      });
    },
    onMutate: () => {
      setSavedMsg(null);
      setSaveError(null);
    },
    onSuccess: (p) => {
      setSavedMsg(`Saved successfully (Policy v${p.version})`);
      queryClient.invalidateQueries({ queryKey: ["privacy-policy", workspaceId] });
      queryClient.invalidateQueries({ queryKey: ["audit-events", workspaceId] });
    },
    onError: (err) => {
      const msg =
        err instanceof ApiError && err.status === 403
          ? "Save failed: only workspace owners and admins can change this policy."
          : err instanceof ApiError && err.status === 501
            ? "Save failed: policy updates are not available in this deployment."
            : err instanceof Error
              ? `Save failed: ${err.message}`
              : "Save failed. Please try again.";
      setSaveError(msg);
    },
  });

  const handleToggle = (setter: (v: boolean) => void, value: boolean) => {
    setSavedMsg(null);
    setSaveError(null);
    setter(value);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">Privacy & activity</h1>
        <p className="mt-1 text-sm text-[var(--ink-secondary)]">
          Control what can be sent to an external AI provider and manage workspace access.
        </p>
      </div>

      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-2">
        <h2 className="text-sm font-semibold">AI provider connection</h2>
        <p className="text-sm text-[var(--ink-secondary)]">
          {llmQuery.isPending
            ? "Checking connection…"
            : llmQuery.isError
              ? describeQueryError(llmQuery.error, "llm")
              : `DeepSeek · ${llmQuery.data.model} · ${llmQuery.data.configured ? "API key configured" : "API key not configured"}`}
        </p>
        <p className="text-xs text-[var(--ink-muted)]">
          External model credentials are managed securely by the workspace deployment administrator.
          External inference stays disabled by default until a workspace owner enables it below.
        </p>
      </section>

      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <ShieldCheck className="h-4 w-4 text-[var(--accent)]" aria-hidden="true" />
            <h2 className="text-sm font-semibold">
              Sharing settings {policyReady ? `(v${policyQuery.data?.version})` : ""}
            </h2>
          </div>
          <div className="text-xs">
            {updateMutation.isPending && <span className="text-[var(--ink-secondary)]">Saving…</span>}
            {!updateMutation.isPending && savedMsg && (
              <span className="font-mono text-[var(--proved)]">{savedMsg}</span>
            )}
            {!updateMutation.isPending && isDirty && !savedMsg && (
              <span className="font-medium text-[var(--tested)]">Unsaved changes</span>
            )}
          </div>
        </div>

        {policyQuery.isPending && (
          <p className="text-sm text-[var(--ink-muted)]">Loading workspace policy…</p>
        )}

        {policyQuery.isError && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-4 py-3 text-xs text-[var(--disproved)]">
            <span>{describeQueryError(policyQuery.error, "policy")}</span>
            {!(policyQuery.error instanceof ApiError && (policyQuery.error.status === 403 || policyQuery.error.status === 501)) && (
              <button
                type="button"
                onClick={() => void policyQuery.refetch()}
                className="rounded border border-[var(--disproved-border)] bg-[var(--surface)] px-2.5 py-1 font-medium hover:underline"
              >
                Retry
              </button>
            )}
          </div>
        )}

        <p className="text-xs leading-relaxed text-[var(--ink-muted)]">The main switch controls external AI requests. The options below choose which kinds of requests are allowed; workspace policy and data classification still apply.</p>
        <fieldset disabled={!policyReady || updateMutation.isPending} className="space-y-3 text-sm disabled:opacity-60">
          <label className="flex cursor-pointer items-start gap-2.5">
            <input
              type="checkbox"
              checked={allowExt}
              onChange={(e) => handleToggle(setAllowExt, e.target.checked)}
              className="mt-0.5 h-4 w-4"
            />
            <span>Allow requests to DeepSeek (main switch)</span>
          </label>
          <label className="flex cursor-pointer items-start gap-2.5">
            <input
              type="checkbox"
              checked={allowMath}
              onChange={(e) => handleToggle(setAllowMath, e.target.checked)}
              className="mt-0.5 h-4 w-4"
            />
            <span>Allow structured equations to be sent for math suggestions</span>
          </label>
          <label className="flex cursor-pointer items-start gap-2.5">
            <input
              type="checkbox"
              checked={allowSql}
              onChange={(e) => handleToggle(setAllowSql, e.target.checked)}
              className="mt-0.5 h-4 w-4"
            />
            <span>Allow anonymized column names to be sent for SQL suggestions</span>
          </label>
          <label className="flex cursor-pointer items-start gap-2.5">
            <input
              type="checkbox"
              checked={allowChat}
              onChange={(e) => handleToggle(setAllowChat, e.target.checked)}
              className="mt-0.5 h-4 w-4"
            />
            <span>
              Allow conversations to be sent to DeepSeek. Sensitive patterns are filtered, but filtering is not guaranteed to catch everything.
            </span>
          </label>
          {policyReady && (
            <div className="flex flex-wrap items-center gap-4 pl-6 pt-1 text-xs text-[var(--ink-muted)]">
              <span>
                Permitted classifications: <span className="font-mono">{allowedClasses.join(", ")}</span>
              </span>
              <label className="inline-flex items-center gap-2">
                <span>Retention (days)</span>
                <input
                  type="number"
                  min={1}
                  max={3650}
                  value={retentionDays}
                  onChange={(e) => {
                    setSavedMsg(null);
                    setSaveError(null);
                    setRetentionDays(Number(e.target.value));
                  }}
                  className="h-8 w-24 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 font-mono text-xs text-[var(--ink)]"
                />
              </label>
            </div>
          )}
        </fieldset>

        {saveError && (
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-md border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-4 py-2.5 text-xs text-[var(--disproved)]">
            <span>{saveError}</span>
            <button
              type="button"
              onClick={() => updateMutation.mutate()}
              disabled={!policyReady || updateMutation.isPending}
              className="rounded border border-[var(--disproved-border)] bg-[var(--surface)] px-2.5 py-1 font-medium hover:underline"
            >
              Retry save
            </button>
          </div>
        )}

        <button
          type="button"
          disabled={!policyReady || updateMutation.isPending}
          onClick={() => updateMutation.mutate()}
          className="btn-press h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white hover:bg-[var(--ink-hover)] disabled:cursor-not-allowed disabled:opacity-50"
        >
          {updateMutation.isPending ? "Saving…" : "Save settings"}
        </button>
      </section>

      {/* Team & memberships (owner/admin only) */}
      <section className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-6 space-y-4">
        <h2 className="text-sm font-semibold">Workspace members</h2>
        {membershipsQuery.isPending ? (
          <p className="text-xs text-[var(--ink-muted)]">Loading memberships…</p>
        ) : membershipsQuery.isError ? (
          <p className="text-xs text-[var(--ink-muted)]">
            {membershipsQuery.error instanceof ApiError && membershipsQuery.error.status === 501
              ? "Membership management is not available in this deployment yet (requires the Python API)."
              : membershipsQuery.error instanceof ApiError && membershipsQuery.error.status === 403
                ? "Membership management is restricted to workspace owners and admins."
                : "Couldn't load workspace memberships."}
          </p>
        ) : (
          <div className="space-y-4">
            <ul className="divide-y divide-[var(--line)] rounded-lg border border-[var(--line)] text-xs">
              {membershipsQuery.data.memberships.map((m) => (
                <li key={m.id} className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5">
                  <div className="min-w-0">
                    <span className="font-mono font-medium text-[var(--ink)]">{m.user_id}</span>
                    {m.email && <span className="ml-2 text-[var(--ink-muted)]">{m.email}</span>}
                  </div>
                  <div className="flex items-center gap-3">
                    <span className="rounded border border-[var(--line-strong)] bg-[var(--bg)] px-2 py-0.5 font-mono text-[11px]">{m.role}</span>
                    <button
                      type="button"
                      disabled={revokeMemberMutation.isPending}
                      onClick={() => revokeMemberMutation.mutate(m.user_id)}
                      className="text-[var(--disproved)] hover:underline disabled:opacity-50"
                    >
                      Revoke
                    </button>
                  </div>
                </li>
              ))}
            </ul>

            <form
              onSubmit={(e) => {
                e.preventDefault();
                if (!newMemberUserId.trim()) return;
                upsertMemberMutation.mutate();
              }}
              className="grid gap-2 sm:grid-cols-[1fr_1fr_140px_auto]"
            >
              <input
                placeholder="User ID"
                value={newMemberUserId}
                onChange={(e) => setNewMemberUserId(e.target.value)}
                className="h-9 rounded-md border border-[var(--line)] px-3 text-xs"
              />
              <input
                placeholder="Email (optional)"
                value={newMemberEmail}
                onChange={(e) => setNewMemberEmail(e.target.value)}
                className="h-9 rounded-md border border-[var(--line)] px-3 text-xs"
              />
              <select
                value={newMemberRole}
                onChange={(e) => setNewMemberRole(e.target.value as typeof newMemberRole)}
                className="h-9 rounded-md border border-[var(--line)] bg-[var(--surface)] px-2 text-xs"
              >
                <option value="viewer">viewer</option>
                <option value="analyst">analyst</option>
                <option value="reviewer">reviewer</option>
                <option value="admin">admin</option>
              </select>
              <button
                type="submit"
                disabled={upsertMemberMutation.isPending || !newMemberUserId.trim()}
                className="h-9 rounded-md bg-[var(--ink)] px-4 text-xs font-medium text-white disabled:opacity-50"
              >
                Add / Update
              </button>
            </form>
            {memberError && <p className="text-xs text-[var(--disproved)]">{memberError}</p>}
          </div>
        )}
      </section>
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
