"use client";

import {
  AlertCircle,
  Check,
  ChevronRight,
  Clock,
  Copy,
  Download,
  FileCode2,
  FileText,
  FileUp,
  Layers,
  LogOut,
  MessageSquarePlus,
  Settings,
  ShieldCheck,
  Sigma,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { WorkspaceDrawer, type DrawerTab } from "@/components/WorkspaceDrawer";
import { FrostedComposer } from "@/components/ui/ruixen-moon-chat";
import {
  API_BASE,
  ApiError,
  apiFetch,
  type ConversationDetail,
  type ConversationSummary,
  type ExportResult,
  type PrivacyMode,
  type RunSummary,
} from "@/lib/api";
import { useSession } from "@/lib/session";

interface AskResponse {
  outcome: "verified" | "chat" | "needs_clarification";
  conversation_id?: string;
  conversation_title?: string;
  message_id?: string;
  model?: string;
  verified?: boolean;
  verification_status?: string;
  badge?: string;
  candidate_source?: "user" | "local_solver" | "llm_proposed";
  not_established?: string;
  data_contract?: {
    metric?: string | null;
    comparison?: string | null;
    threshold?: number | null;
    threshold_unit?: string | null;
    threshold_celsius?: number | null;
    value_unit?: string;
    element?: string | null;
    target_date?: string | null;
    missing_fields?: string[];
    ambiguities?: string[];
  } | null;
  provenance?: { kind: "local_rules" | "local_verifier" | "llm"; knowledge_base_used: boolean; llm_used: boolean; candidate_source?: string };
  run_id?: string;
  contract_id?: string;
  adapter?: string;
  status?: "PROVED_SCOPED" | "TESTED_SNAPSHOT" | "DISPROVED" | "UNKNOWN" | "REJECTED";
  state?: string;
  private_mode?: boolean;
  predicate?: string;
  candidate?: string;
  headline: string;
  summary: string;
  counterexample_text?: string | null;
  counterexample_assignment?: Record<string, string> | null;
  corrected_cases?: string[];
  assumptions?: string[];
  suggestions?: string[];
  evidence?: {
    checker_version?: string | null;
    content_hash?: string | null;
    manifest_signature?: string | null;
    snapshot_sha256?: string | null;
    steps?: string[];
    not_established?: string;
    obligations?: Array<{
      obligation: string;
      status: string;
      reason_code: string;
      duration_ms: number;
      witness?: Record<string, unknown> | null;
    }>;
    lineage?: Array<{
      parent_kind: string;
      parent_id: string;
      relation: string;
      child_kind: string;
      child_id: string;
    }>;
  };
  privacy?: {
    mode?: PrivacyMode;
    classification?: string;
    provider?: string;
    decision: string;
    egress_allowed: boolean;
    policy_version: number;
    reason_codes: string[];
    detector_hits?: string[];
  };
}

interface Turn {
  id: string;
  prompt: string;
  attachmentName?: string;
  attachmentContent?: string;
  pending?: boolean;
  error?: string;
  response?: AskResponse;
}

// The API accepts at most 20 turns of 4000 characters each.
function serializeHistory(turns: Turn[]): Array<{ role: "user" | "assistant"; content: string }> {
  return turns
    .filter((turn): turn is Turn & { response: AskResponse } => Boolean(turn.response))
    .slice(-10)
    .flatMap((turn) => [
      { role: "user" as const, content: turn.prompt },
      {
        role: "assistant" as const,
        content: turn.response.headline
          ? `${turn.response.headline}\n${turn.response.summary}`
          : turn.response.summary,
      },
    ])
    .filter((entry) => entry.content.length > 0)
    .map((entry) => ({ ...entry, content: Array.from(entry.content).slice(0, 4000).join("") }))
    .map((entry) => ({ ...entry, content: entry.content.slice(0, 4000).replace(/[\uD800-\uDBFF]$/, "") }))
    .filter((entry) => entry.content.length > 0);
}

const CHECK_STAGES = [
  "Thinking…",
  "Checking details…",
  "Validating evidence…",
];

function nextTurnId(): string {
  if (typeof crypto !== "undefined" && typeof crypto.randomUUID === "function") {
    return crypto.randomUUID();
  }
  return `${Date.now()}-${Math.random().toString(36).slice(2, 10)}`;
}

function renderInlineText(text: string): React.ReactNode {
  const parts = text.split(/(`[^`]+`|\*\*[^*]+\*\*)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded-md border border-white/60 bg-white/55 px-1.5 py-0.5 font-mono text-[0.9em] text-[var(--ink)]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold text-[var(--ink)]">
          {part.slice(2, -2)}
        </strong>
      );
    }
    return <span key={idx}>{part}</span>;
  });
}

function GlassCard({
  children,
  className = "",
}: {
  children: React.ReactNode;
  className?: string;
}) {
  return (
    <div className={`liquid-glass-light overflow-hidden rounded-[26px] ${className}`}>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-8 top-0 h-px bg-gradient-to-r from-transparent via-white/95 to-transparent"
      />
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-x-0 top-0 h-16 bg-gradient-to-b from-white/30 to-transparent"
      />
      <div className="relative z-10">{children}</div>
    </div>
  );
}

function Disclosure({
  title,
  meta,
  children,
}: {
  title: string;
  meta?: string;
  children: React.ReactNode;
}) {
  const [open, setOpen] = useState(false);
  return (
    <div className="border-t border-[#281110]/10 first:border-t-0">
      <button
        type="button"
        aria-expanded={open}
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 py-3.5 text-left text-sm text-[var(--ink-secondary)] hover:text-[var(--ink)]"
      >
        <span className="inline-flex items-center gap-2 font-medium">
          <ChevronRight
            className={`h-4 w-4 text-[var(--ink-muted)] transition-transform duration-150 ${open ? "rotate-90" : ""}`}
            aria-hidden="true"
          />
          {title}
        </span>
        {meta && <span className="font-mono text-[11px] text-[var(--ink-muted)]">{meta}</span>}
      </button>
      {open && <div className="pb-4 pl-6 text-xs text-[var(--ink-secondary)]">{children}</div>}
    </div>
  );
}

function ResultCard({
  response,
  token,
  workspaceId,
  onFollowUp,
}: {
  response: AskResponse;
  token: string | null;
  workspaceId: string | null;
  onFollowUp: (prefill?: string, autoSubmit?: boolean) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [exporting, setExporting] = useState(false);

  const handleCopy = async () => {
    const parts = [response.headline, "", response.summary];
    if (response.counterexample_text) parts.push("", `Counterexample: ${response.counterexample_text}`);
    if (response.corrected_cases?.length) parts.push("", "Corrected answer:", ...response.corrected_cases.map((c) => `  ${c}`));
    try {
      await navigator.clipboard.writeText(parts.join("\n"));
      setCopied(true);
      setTimeout(() => setCopied(false), 1800);
    } catch {
      // Clipboard API may be blocked in restricted browser contexts.
    }
  };

  const handleExport = async () => {
    if (!response.run_id || !token || !workspaceId) return;
    setExporting(true);
    try {
      const exp = await apiFetch<ExportResult>(`/v1/runs/${response.run_id}/exports`, {
        method: "POST",
        token,
        workspaceId,
        body: { format: "markdown" },
      });
      const dlHeaders: Record<string, string> = { "X-Workspace-Id": workspaceId };
      if (token !== "better-auth") dlHeaders.Authorization = `Bearer ${token}`;
      const dl = await fetch(`${API_BASE}${exp.download_url}`, { headers: dlHeaders });
      if (!dl.ok) return;
      const blob = await dl.blob();
      const url = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = url;
      a.download = `axiara-report-${response.run_id.slice(0, 8)}.md`;
      a.click();
      URL.revokeObjectURL(url);
    } finally {
      setExporting(false);
    }
  };

  if (response.outcome === "chat") {
    const filteredHits = response.privacy?.detector_hits?.filter(Boolean) ?? [];
    const wasFiltered = Boolean(response.privacy?.egress_allowed && filteredHits.length > 0);
    return (
      <GlassCard className="px-5 py-4 sm:px-8 sm:py-6">
        <div className="space-y-3">
          <div className="body-pretty whitespace-pre-wrap text-[14px] leading-relaxed text-[var(--ink)] sm:text-[15.5px] sm:leading-[1.7]">
            {renderInlineText(response.summary)}
          </div>
          {wasFiltered && (
            <p className="text-[11px] text-[var(--ink-muted)]">
              Filtered sensitive info before sending: {filteredHits.map((h) => h.replace(/_/g, " ")).join(", ")}.
            </p>
          )}
          <div className="pt-0.5">
            <button
              type="button"
              onClick={handleCopy}
              className="btn-press liquid-glass-pill inline-flex h-8 items-center gap-1.5 rounded-full px-3 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
            >
              {copied ? (
                <Check className="h-3.5 w-3.5 text-[var(--proved)]" aria-hidden="true" />
              ) : (
                <Copy className="h-3.5 w-3.5" aria-hidden="true" />
              )}
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
        </div>
      </GlassCard>
    );
  }

  if (response.outcome === "needs_clarification") {
    return (
      <GlassCard className="px-5 py-4 sm:px-8 sm:py-6">
        <div className="space-y-2.5">
          {response.headline && (
            <h2 className="heading-balance text-base font-semibold tracking-tight text-[var(--ink)] sm:text-lg">{response.headline}</h2>
          )}
          <p className="body-pretty text-[14px] leading-relaxed text-[var(--ink-secondary)] sm:text-[15.5px] sm:leading-[1.7]">
            {renderInlineText(response.summary)}
          </p>
        </div>
      </GlassCard>
    );
  }

  const isProved = response.status === "PROVED_SCOPED";
  const isTested = response.status === "TESTED_SNAPSHOT";
  const isDisproved = response.status === "DISPROVED";

  return (
    <GlassCard className="px-5 py-4 sm:px-8 sm:py-6">
      <div className="space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="heading-balance text-lg font-semibold leading-snug tracking-tight text-[var(--ink)] sm:text-xl">
            {response.headline}
          </h2>
          <span
            className={`inline-flex items-center rounded-full border px-2.5 py-0.5 text-xs font-medium ${
              isProved
                ? "border-[var(--proved-border)] bg-[var(--proved-bg)]/80 text-[var(--proved)]"
                : isTested
                  ? "border-[var(--tested-border)] bg-[var(--tested-bg)]/80 text-[var(--tested)]"
                  : isDisproved
                    ? "border-[var(--disproved-border)] bg-[var(--disproved-bg)]/80 text-[var(--disproved)]"
                    : "border-[var(--unknown-border)] bg-[var(--unknown-bg)]/80 text-[var(--unknown)]"
            }`}
          >
            {isProved
              ? "Verified"
              : isTested
                ? "Data checked"
                : isDisproved
                  ? "Issue found"
                  : "Inconclusive"}
          </span>
        </div>

        <p className="body-pretty whitespace-pre-wrap text-[14px] leading-relaxed text-[var(--ink-secondary)] sm:text-[15.5px] sm:leading-[1.7]">
          {renderInlineText(response.summary)}
        </p>

        {response.predicate && (
          <p className="break-words font-mono text-sm text-[var(--ink-secondary)]">
            {response.predicate}{response.candidate ? `  |  Proposed: ${response.candidate}` : ""}
          </p>
        )}
        {response.counterexample_text && (
          <div className="rounded-[18px] border border-[var(--disproved-border)]/90 bg-[var(--disproved-bg)]/68 p-4 shadow-[inset_0_1px_0_rgba(255,255,255,0.65)] backdrop-blur-md">
            <p className="text-xs font-semibold uppercase tracking-wider text-[var(--disproved)]">Counterexample found</p>
            <p className="body-pretty mt-1 text-[14px] leading-relaxed text-[var(--ink)] sm:text-[14.5px]">{response.counterexample_text}</p>
          </div>
        )}

        {/* Corrected Answer */}
        {response.corrected_cases && response.corrected_cases.length > 0 && (
          <div className="liquid-glass-subtle rounded-[18px] p-4">
            <p className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-muted)]">Corrected answer</p>
            <ul className="mt-2 space-y-1 font-mono text-sm text-[var(--ink)]">
              {response.corrected_cases.map((line) => (
                <li key={line}>{line}</li>
              ))}
            </ul>
          </div>
        )}

        {/* Progressive Disclosure Accordions */}
        <div className="liquid-glass-subtle rounded-[18px] px-5">
          <Disclosure
            title="View verification evidence"
            meta={response.evidence?.obligations?.length ? `${response.evidence.obligations.length} checks` : response.status}
          >
            <div className="space-y-3">
              {response.evidence?.obligations && response.evidence.obligations.length > 0 && (
                <ul className="space-y-1.5">
                  {response.evidence.obligations.map((obl) => (
                    <li
                      key={obl.obligation}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-white/55 bg-white/48 px-3 py-2 font-mono text-[11px]"
                    >
                      <span className="text-[var(--ink)]">{obl.obligation}</span>
                      <span className="flex items-center gap-2">
                        <span className="tabular-nums text-[var(--ink-muted)]">{obl.duration_ms} ms</span>
                        <span
                          className={
                            obl.status === "DISPROVED"
                              ? "font-semibold text-[var(--disproved)]"
                              : obl.status === "PROVED_SCOPED"
                                ? "font-semibold text-[var(--proved)]"
                                : "font-semibold text-[var(--unknown)]"
                          }
                        >
                          {obl.status}
                        </span>
                      </span>
                    </li>
                  ))}
                </ul>
              )}
              {response.evidence?.steps && response.evidence.steps.length > 0 && (
                <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed text-[var(--ink-secondary)]">
                  {response.evidence.steps.map((step, i) => (
                    <li key={i}>{step}</li>
                  ))}
                </ul>
              )}
              {(response.evidence?.not_established || response.not_established) && (
                <p className="rounded-lg border border-white/55 bg-white/40 px-3 py-2 text-xs leading-relaxed text-[var(--ink-secondary)]">
                  <strong className="font-semibold text-[var(--ink)]">Not established: </strong>
                  {response.evidence?.not_established || response.not_established}
                </p>
              )}
              <div className="space-y-1 font-mono text-[11px] text-[var(--ink-muted)]">
                {response.evidence?.checker_version && <p>Engine: {response.evidence.checker_version}</p>}
                {response.evidence?.content_hash && <p className="break-all">Export integrity: SHA-256 hash available ({response.evidence.content_hash})</p>}
                <p className="break-all">
                  Signature:{" "}
                  {response.evidence?.manifest_signature && response.evidence.manifest_signature.trim()
                    ? `Signed (${response.evidence.manifest_signature.slice(0, 40)}…)`
                    : "Not signed"}
                </p>
                {response.run_id && (
                  <p className="pt-1">
                    <Link href={`/runs/view?id=${encodeURIComponent(response.run_id)}`} className="text-[var(--accent)] hover:underline">
                      Open full technical trace →
                    </Link>
                  </p>
                )}
              </div>
            </div>
          </Disclosure>

          <Disclosure title="View assumptions" meta={`${response.assumptions?.length ?? 0}`}>
            <ul className="list-disc space-y-1 pl-4 text-xs leading-relaxed">
              {(response.assumptions ?? ["No additional assumptions recorded."]).map((a) => (
                <li key={a}>{a}</li>
              ))}
            </ul>
          </Disclosure>

          <Disclosure
            title="View privacy decision"
            meta={response.privacy?.egress_allowed ? "Approved egress" : "Kept private"}
          >
            <p className="leading-relaxed">
              {response.privacy?.egress_allowed
                ? `Shield approved external processing (${response.privacy.mode ?? "external"}, provider: ${response.privacy.provider ?? "deepseek"}, policy v${response.privacy.policy_version}).`
                : `Nothing left your workspace. Mode: ${response.privacy?.mode ?? "private"} · Decision: ${response.privacy?.decision ?? "LOCAL_ONLY"} (policy v${response.privacy?.policy_version ?? 1}).`}
            </p>
          </Disclosure>
        </div>

        {/* Subtle Action Buttons */}
        <div className="flex flex-wrap items-center gap-2.5 pt-1">
          <button
            type="button"
            onClick={handleCopy}
            className="btn-press liquid-glass-pill inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
          >
            {copied ? <Check className="h-3.5 w-3.5 text-[var(--proved)]" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
            {copied ? "Copied" : "Copy answer"}
          </button>
          {response.run_id && (
            <button
              type="button"
              disabled={exporting}
              onClick={handleExport}
              className="btn-press liquid-glass-pill inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)] disabled:opacity-60"
            >
              <Download className="h-3.5 w-3.5" aria-hidden="true" />
              {exporting ? "Exporting…" : "Export report"}
            </button>
          )}
          <button
            type="button"
            onClick={() => {
              if (response.predicate && response.corrected_cases?.length) {
                onFollowUp(`Verify ${response.predicate} with answer ${response.corrected_cases.join("; ")}`, true);
              } else {
                onFollowUp(response.predicate ? `Follow up on ${response.predicate}: ` : "", false);
              }
            }}
            className="btn-press liquid-glass-pill inline-flex h-9 items-center gap-1.5 rounded-full px-4 text-xs font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
            {response.corrected_cases?.length ? "Verify corrected answer" : "Ask a follow-up"}
          </button>
        </div>
      </div>
    </GlassCard>
  );
}

export default function AxiaraHomePage() {
  const { token, workspaceId, ensureSession, signOut, signOutError, clearSignOutError } = useSession();
  const [prompt, setPrompt] = useState("");
  const [attachment, setAttachment] = useState<{ name: string; content: string } | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [loading, setLoading] = useState(false);
  const [stageIdx, setStageIdx] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [recentRuns, setRecentRuns] = useState<RunSummary[]>([]);
  const [conversations, setConversations] = useState<ConversationSummary[]>([]);
  const [conversationsState, setConversationsState] = useState<"loading" | "ok" | "unavailable" | "error">("loading");
  const [activeConversationId, setActiveConversationId] = useState<string | null>(null);
  const [restoringConversation, setRestoringConversation] = useState(false);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("history");
  const [modelName, setModelName] = useState<string>("DeepSeek");
  const [focusSignal, setFocusSignal] = useState(0);

  const fileRef = useRef<HTMLInputElement>(null);
  const latestTurnRef = useRef<HTMLDivElement>(null);
  const prevTurnsLenRef = useRef(0);
  const convLoadSeqRef = useRef(0);
  const restoredForWorkspaceRef = useRef<string | null>(null);

  const activeConvStorageKey = (wsId: string) => `axiara:active-conv:${wsId}`;

  const syncActiveConversation = (wsId: string | null, convId: string | null) => {
    setActiveConversationId(convId);
    if (typeof window === "undefined") return;
    const url = new URL(window.location.href);
    if (convId) {
      url.searchParams.set("c", convId);
    } else {
      url.searchParams.delete("c");
    }
    window.history.replaceState({}, "", url.pathname + url.search + url.hash);
    if (wsId) {
      try {
        if (convId) window.localStorage.setItem(activeConvStorageKey(wsId), convId);
        else window.localStorage.removeItem(activeConvStorageKey(wsId));
      } catch {
        // ignore storage quota / privacy mode failures
      }
    }
  };

  const loadRuns = async () => {
    try {
      const sess = token && workspaceId ? { token, workspaceId } : await ensureSession();
      const d = await apiFetch<{ runs: RunSummary[] }>("/v1/runs", {
        token: sess.token,
        workspaceId: sess.workspaceId,
      });
      setRecentRuns(d.runs.slice(0, 25));
    } catch {
      // non-blocking
    }
  };

  const loadModelConfig = async () => {
    try {
      const sess = token && workspaceId ? { token, workspaceId } : await ensureSession();
      const settings = await apiFetch<{ llm?: { model?: string } }>("/v1/settings", {
        token: sess.token,
        workspaceId: sess.workspaceId,
      });
      if (settings.llm?.model) setModelName(settings.llm.model);
    } catch {
      // fall back to generic provider label
    }
  };

  const loadConversations = async (silent = false) => {
    if (!silent) setConversationsState("loading");
    try {
      const sess = token && workspaceId ? { token, workspaceId } : await ensureSession();
      const d = await apiFetch<{ conversations: ConversationSummary[] }>("/v1/conversations", {
        token: sess.token,
        workspaceId: sess.workspaceId,
      });
      setConversations(d.conversations);
      setConversationsState("ok");
    } catch (err) {
      if (err instanceof ApiError && err.status === 501) {
        setConversationsState("unavailable");
      } else {
        setConversationsState("error");
      }
    }
  };

  const loadConversationById = async (convId: string, wsOverride?: string, tokenOverride?: string) => {
    const seq = ++convLoadSeqRef.current;
    setRestoringConversation(true);
    setErrorMsg(null);
    try {
      const sess =
        tokenOverride && wsOverride
          ? { token: tokenOverride, workspaceId: wsOverride }
          : token && workspaceId
            ? { token, workspaceId }
            : await ensureSession();
      const detail = await apiFetch<ConversationDetail>(`/v1/conversations/${encodeURIComponent(convId)}`, {
        token: sess.token,
        workspaceId: sess.workspaceId,
      });
      if (seq !== convLoadSeqRef.current) return;
      const restoredTurns: Turn[] = detail.messages.map((m) => ({
        id: m.id,
        prompt: m.prompt,
        attachmentName: m.attachment_name ?? undefined,
        response: m.response as unknown as AskResponse,
      }));
      setTurns(restoredTurns);
      syncActiveConversation(sess.workspaceId, detail.id);
    } catch (err) {
      if (seq !== convLoadSeqRef.current) return;
      if (err instanceof ApiError && (err.status === 404 || err.status === 403 || err.status === 501)) {
        syncActiveConversation(wsOverride ?? workspaceId, null);
        setTurns([]);
      } else {
        setErrorMsg("Couldn't restore the saved conversation. Try again from History.");
      }
    } finally {
      if (seq === convLoadSeqRef.current) setRestoringConversation(false);
    }
  };

  const handleRenameConversation = async (id: string, title: string) => {
    const sess = token && workspaceId ? { token, workspaceId } : await ensureSession();
    await apiFetch<{ id: string; title: string }>(`/v1/conversations/${encodeURIComponent(id)}`, {
      method: "PATCH",
      token: sess.token,
      workspaceId: sess.workspaceId,
      body: { title },
    });
    await loadConversations(true);
  };

  const handleDeleteConversation = async (id: string) => {
    const sess = token && workspaceId ? { token, workspaceId } : await ensureSession();
    await apiFetch<{ deleted: boolean; id: string }>(`/v1/conversations/${encodeURIComponent(id)}`, {
      method: "DELETE",
      token: sess.token,
      workspaceId: sess.workspaceId,
    });
    if (activeConversationId === id) {
      convLoadSeqRef.current++;
      syncActiveConversation(sess.workspaceId, null);
      setTurns([]);
      setErrorMsg(null);
      setPrompt("");
      setAttachment(null);
    }
    await loadConversations(true);
  };

  // Load recent runs & conversation list, and restore active conversation on reload/workspace change.
  useEffect(() => {
    if (!token || !workspaceId) return;
    void loadRuns();
    void loadConversations();
    void loadModelConfig();

    if (restoredForWorkspaceRef.current !== workspaceId) {
      const prevWs = restoredForWorkspaceRef.current;
      restoredForWorkspaceRef.current = workspaceId;
      if (prevWs !== null && prevWs !== workspaceId) {
        setTurns([]);
        setActiveConversationId(null);
      }
      if (typeof window !== "undefined") {
        const urlConv = new URLSearchParams(window.location.search).get("c");
        let savedConv: string | null = null;
        try {
          savedConv = window.localStorage.getItem(activeConvStorageKey(workspaceId));
        } catch {
          savedConv = null;
        }
        const target = urlConv || savedConv;
        if (target) {
          void loadConversationById(target, workspaceId, token);
        }
      }
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [token, workspaceId]);

  const openDrawer = (tab: DrawerTab) => {
    setDrawerTab(tab);
    setDrawerOpen(true);
    if (tab === "history") {
      void loadConversations(true);
      void loadRuns();
    }
  };

  useEffect(() => {
    if (!loading) {
      setStageIdx(0);
      return;
    }
    const t = setInterval(() => setStageIdx((i) => (i + 1) % CHECK_STAGES.length), 850);
    return () => clearInterval(t);
  }, [loading]);

  const runAskRequest = async (
    turnId: string,
    text: string,
    file: { name: string; content: string } | null,
    historyPayload: Array<{ role: "user" | "assistant"; content: string }>,
  ) => {
    setErrorMsg(null);
    setLoading(true);
    try {
      let sess = await ensureSession();
      let res: AskResponse;
      const bodyPayload = {
        prompt: text,
        conversation_id: activeConversationId || undefined,
        attachment_content: file?.content || undefined,
        attachment_name: file?.name || undefined,
        history: historyPayload,
        privacy_mode: "auto",
        classification: "public",
      };
      try {
        res = await apiFetch<AskResponse>("/v1/ask", {
          method: "POST",
          token: sess.token,
          workspaceId: sess.workspaceId,
          body: bodyPayload,
        });
      } catch (firstErr) {
        if (firstErr instanceof ApiError && (firstErr.status === 401 || firstErr.status === 403)) {
          sess = await ensureSession(true);
          res = await apiFetch<AskResponse>("/v1/ask", {
            method: "POST",
            token: sess.token,
            workspaceId: sess.workspaceId,
            body: bodyPayload,
          });
        } else {
          throw firstErr;
        }
      }
      if (res.conversation_id) {
        syncActiveConversation(sess.workspaceId, res.conversation_id);
      }
      if (res.model) {
        setModelName(res.model);
      }
      setTurns((prev) =>
        prev.map((t) => (t.id === turnId ? { ...t, pending: false, error: undefined, response: res } : t)),
      );
      void loadConversations(true);
      void loadRuns();
    } catch (err) {
      const msg = err instanceof Error ? err.message : "Something went wrong while verifying.";
      setTurns((prev) =>
        prev.map((t) => (t.id === turnId ? { ...t, pending: false, error: msg } : t)),
      );
      setErrorMsg(msg);
    } finally {
      setLoading(false);
    }
  };

  const submitPrompt = async (overrideText?: string, overrideAttach?: { name: string; content: string } | null) => {
    if (loading) return;
    const rawText = (overrideText ?? prompt).trim();
    const file = overrideAttach !== undefined ? overrideAttach : attachment;
    if (!rawText && !file) return;

    const userPrompt = rawText || `Analyze ${file?.name}`;
    const historyPayload = serializeHistory(turns);

    const turnId = nextTurnId();
    // Append user prompt optimistically BEFORE clearing input or awaiting network
    // so submitted text never vanishes for even a single frame.
    setTurns((prev) => [
      ...prev,
      {
        id: turnId,
        prompt: userPrompt,
        attachmentName: file?.name,
        attachmentContent: file?.content,
        pending: true,
      },
    ]);
    setPrompt("");
    setAttachment(null);

    await runAskRequest(turnId, userPrompt, file, historyPayload);
  };

  const retryTurn = async (turn: Turn) => {
    if (loading) return;
    const idx = turns.findIndex((t) => t.id === turn.id);
    const priorHistory = serializeHistory(turns.slice(0, idx >= 0 ? idx : turns.length));
    setTurns((prev) =>
      prev.map((t) => (t.id === turn.id ? { ...t, pending: true, error: undefined } : t)),
    );
    await runAskRequest(
      turn.id,
      turn.prompt,
      turn.attachmentName ? { name: turn.attachmentName, content: turn.attachmentContent ?? "" } : null,
      priorHistory,
    );
  };

  const MAX_ASK_FILE_BYTES = 2_000_000;

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    if (f.size > MAX_ASK_FILE_BYTES) {
      setErrorMsg("Attachment exceeds the 2 MB limit for Ask. Use Connected Sources for larger datasets.");
      e.target.value = "";
      return;
    }
    const reader = new FileReader();
    reader.onload = () => {
      setAttachment({ name: f.name, content: String(reader.result || "") });
    };
    reader.onerror = () => {
      setErrorMsg("Could not read the selected file. Please try again.");
    };
    reader.readAsText(f);
    e.target.value = "";
  };

  useEffect(() => {
    // Scroll to the newly added turn's top edge so the user's prompt bubble
    // remains clearly visible below the header instead of vanishing upward.
    if (turns.length > prevTurnsLenRef.current) {
      requestAnimationFrame(() => {
        latestTurnRef.current?.scrollIntoView({ behavior: "smooth", block: "start" });
      });
    }
    prevTurnsLenRef.current = turns.length;
  }, [turns.length]);

  const hasConversation = turns.length > 0;

  const composerMenuItems = [
    {
      label: "Verify an equation",
      description: "Check a math expression",
      icon: <Sigma className="h-4 w-4" aria-hidden="true" />,
      onClick: () => {
        setPrompt("Verify ");
        setFocusSignal((n) => n + 1);
      },
    },
    {
      label: "Upload CSV",
      description: "Attach a dataset from your device",
      icon: <FileUp className="h-4 w-4" aria-hidden="true" />,
      onClick: () => fileRef.current?.click(),
    },
    {
      label: "Data sources",
      description: "Add and review data for checks",
      icon: <Layers className="h-4 w-4" aria-hidden="true" />,
      href: "/sources",
      dividerBefore: true,
    },
    {
      label: "Check an answer",
      description: "Set up a math or data check",
      icon: <FileCode2 className="h-4 w-4" aria-hidden="true" />,
      href: "/new",
    },
    {
      label: "Privacy & activity",
      description: "Control sharing and review activity",
      icon: <ShieldCheck className="h-4 w-4" aria-hidden="true" />,
      href: "/privacy",
    },
    {
      label: "History",
      description: "Browse saved chats and checks",
      icon: <Clock className="h-4 w-4" aria-hidden="true" />,
      onClick: () => openDrawer("history"),
    },
  ];

  const resetChat = () => {
    convLoadSeqRef.current++;
    syncActiveConversation(workspaceId, null);
    setTurns([]);
    setErrorMsg(null);
    setPrompt("");
    setAttachment(null);
    setRestoringConversation(false);
  };

  return (
    <div className="relative min-h-screen w-full text-[var(--ink)]">
      <input ref={fileRef} type="file" accept=".csv,.txt,.json" className="hidden" onChange={handleFileChange} />

      {/* Permanent full-bleed plain meadow background — NEVER changes before or after sending */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 z-0 bg-cover bg-center bg-no-repeat"
        style={{ backgroundImage: "url('/axiara-ask-bg.jpg')" }}
      />
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-0 z-0 bg-[linear-gradient(180deg,rgba(247,243,242,0.04)_0%,transparent_48%,rgba(32,12,13,0.20)_72%,rgba(32,12,13,0.58)_100%)]"
      />

      {/* Floating frosted sidebar drawer for History & Settings */}
      <WorkspaceDrawer
        open={drawerOpen}
        tab={drawerTab}
        onTabChange={(next) => {
          setDrawerTab(next);
          if (next === "history") {
            void loadConversations(true);
            void loadRuns();
          }
        }}
        onClose={() => setDrawerOpen(false)}
        onNewCheck={resetChat}
        runs={recentRuns}
        onRefreshRuns={() => void loadRuns()}
        conversations={conversations}
        conversationsState={conversationsState}
        activeConversationId={activeConversationId}
        onSelectConversation={(id) => void loadConversationById(id)}
        onRenameConversation={handleRenameConversation}
        onDeleteConversation={handleDeleteConversation}
        onRefreshConversations={() => void loadConversations()}
        onModelChange={(m) => setModelName(m)}
        workspaceId={workspaceId}
      />

      {/* Subtle top edge fade behind floating header pills */}
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-x-0 top-0 z-20 h-20 bg-gradient-to-b from-[#ECE6E7]/45 via-[#ECE6E7]/16 to-transparent"
      />

      {/* Permanent floating header — identical before and after sending */}
      <header className="fixed inset-x-0 top-0 z-30">
        <div className="mx-auto flex max-w-7xl items-center justify-between gap-2 px-3 py-3 sm:px-7 sm:py-4">
          <Link
            href="/"
            className="liquid-glass-pill inline-flex h-11 shrink-0 items-center gap-2 rounded-full px-3 text-[15px] font-medium tracking-tight text-[var(--ink)] sm:h-9 sm:px-3.5"
          >
            <BrandMark size={18} />
            <span>Axiara</span>
          </Link>

          <div className="flex min-w-0 items-center gap-1.5 sm:gap-2">
            {hasConversation && (
              <button
                type="button"
                onClick={resetChat}
                aria-label="New chat"
                className="btn-press liquid-glass-pill inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[var(--ink)] sm:h-9 sm:w-auto sm:px-4 sm:text-xs sm:font-medium"
              >
                <MessageSquarePlus className="h-[18px] w-[18px] sm:hidden" aria-hidden="true" />
                <span className="sr-only sm:not-sr-only">New chat</span>
              </button>
            )}
            <button
              type="button"
              onClick={() => openDrawer("history")}
              aria-label="History"
              className="btn-press liquid-glass-pill inline-flex h-11 w-11 shrink-0 items-center justify-center gap-1.5 rounded-full text-[var(--ink)] sm:h-9 sm:w-auto sm:px-4 sm:text-xs sm:font-medium"
            >
              <Clock className="h-[18px] w-[18px] sm:h-3.5 sm:w-3.5" aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">History</span>
            </button>
            <button
              type="button"
              onClick={() => openDrawer("settings")}
              aria-label="Open settings"
              className="btn-press liquid-glass-pill inline-flex h-11 w-11 shrink-0 items-center justify-center gap-1.5 rounded-full text-[var(--ink)] sm:h-9 sm:w-auto sm:px-4 sm:text-xs sm:font-medium"
            >
              <Settings className="h-[18px] w-[18px] sm:h-3.5 sm:w-3.5" aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">Settings</span>
            </button>
            <button type="button" onClick={signOut} aria-label="Sign out"
              className="btn-press liquid-glass-pill inline-flex h-11 w-11 shrink-0 items-center justify-center rounded-full text-[var(--ink)] sm:h-9 sm:w-auto sm:px-4 sm:text-xs sm:font-medium">
              <LogOut className="h-[18px] w-[18px] sm:hidden" aria-hidden="true" />
              <span className="sr-only sm:not-sr-only">Sign out</span>
            </button>
          </div>
        </div>
      </header>

      {signOutError && (
        <div
          role="alert"
          className="fixed right-4 top-16 z-40 flex items-center gap-3 rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-4 py-2 text-xs text-[var(--disproved)] shadow-md"
        >
          <span>{signOutError}</span>
          <button type="button" onClick={clearSignOutError} className="font-semibold underline">
            Dismiss
          </button>
        </div>
      )}

      {/* Main stage floating over the permanent plain meadow artwork */}
      {restoringConversation && !hasConversation ? (
        <main className="relative z-10 flex min-h-screen w-full flex-col items-center justify-center px-4">
          <div className="liquid-glass-light inline-flex items-center gap-3 rounded-full px-6 py-3 text-sm font-medium text-[var(--ink-secondary)]">
            <span className="animate-pulse-soft inline-flex">
              <BrandMark size={17} />
            </span>
            <span>Restoring conversation…</span>
          </div>
        </main>
      ) : !hasConversation ? (
        <main className="relative z-10 flex min-h-[100svh] w-full flex-col items-center justify-end px-4 pt-24 pb-[18svh] sm:min-h-screen sm:justify-center sm:px-8 sm:pt-20 sm:pb-[12vh]">
          <div className="w-full max-w-4xl">
            <div className="mb-5 text-center sm:mb-7">
              <h1 className="text-[clamp(1.7rem,7vw,1.95rem)] leading-tight sm:text-[clamp(1.9rem,3.8vw,2.85rem)] font-semibold tracking-[-0.035em] text-[#281110]">
                What would you like to verify?
              </h1>
            </div>

            <FrostedComposer
              value={prompt}
              onChange={setPrompt}
              onSubmit={() => submitPrompt()}
              onAttachClick={() => fileRef.current?.click()}
              attachmentName={attachment?.name ?? null}
              onClearAttachment={() => setAttachment(null)}
              modelLabel={modelName === "DeepSeek" ? "DeepSeek" : `DeepSeek · ${modelName}`}
              menuItems={composerMenuItems}
              menuPlacement="down"
              submitting={loading}
              error={errorMsg}
              focusSignal={focusSignal}
            />
          </div>
        </main>
      ) : (
        <>
          <main className="relative z-10 mx-auto flex min-h-screen w-full max-w-[1000px] flex-col px-4 pt-24 pb-48 sm:px-7 sm:pb-72">
            <div className="flex flex-col gap-6 sm:gap-8">
              {turns.map((turn, idx) => {
                const isLatest = idx === turns.length - 1;
                return (
                  <div
                    key={turn.id}
                    ref={isLatest ? latestTurnRef : undefined}
                    className="scroll-mt-24 scroll-mb-48 space-y-3 sm:scroll-mb-72 sm:space-y-4"
                  >
                    <div className="flex justify-end">
                      <div className="liquid-glass-dark max-w-[82%] overflow-hidden rounded-[22px] rounded-tr-md px-4 py-3 text-[14px] leading-relaxed text-[#FCF6F5] sm:px-5 sm:py-3.5 sm:text-[15.5px]">
                        <div
                          aria-hidden="true"
                          className="pointer-events-none absolute inset-x-4 top-0 h-px bg-gradient-to-r from-transparent via-[#FFF7F5]/50 to-transparent"
                        />
                        <p className="relative z-10 whitespace-pre-wrap break-words">{turn.prompt}</p>
                        {turn.attachmentName && (
                          <p className="relative z-10 mt-1.5 inline-flex items-center gap-1.5 font-mono text-[11px] text-[#E2A187]">
                            <FileText className="h-3 w-3" aria-hidden="true" />
                            {turn.attachmentName}
                          </p>
                        )}
                      </div>
                    </div>

                    {turn.pending ? (
                      <GlassCard className="px-7 py-5 sm:px-8">
                        <div className="inline-flex items-center gap-3 text-sm font-medium text-[var(--ink-secondary)]">
                          <span className="animate-pulse-soft inline-flex">
                            <BrandMark size={17} />
                          </span>
                          <span>{CHECK_STAGES[stageIdx]}</span>
                        </div>
                      </GlassCard>
                    ) : turn.error ? (
                      <GlassCard className="px-7 py-5 sm:px-8">
                        <div className="flex flex-wrap items-center justify-between gap-3">
                          <div className="flex items-start gap-2.5 text-sm text-[var(--disproved)]">
                            <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" aria-hidden="true" />
                            <span>{turn.error}</span>
                          </div>
                          <button
                            type="button"
                            onClick={() => retryTurn(turn)}
                            className="btn-press liquid-glass-pill inline-flex h-8.5 items-center rounded-full px-3.5 text-xs font-medium text-[var(--ink)]"
                          >
                            Retry
                          </button>
                        </div>
                      </GlassCard>
                    ) : turn.response ? (
                      <ResultCard
                        response={turn.response}
                        token={token}
                        workspaceId={workspaceId}
                        onFollowUp={(prefill, autoSubmit) => {
                          if (autoSubmit && prefill) {
                            void submitPrompt(prefill);
                            return;
                          }
                          if (prefill) {
                            setPrompt((cur) => (cur.trim() ? cur : prefill));
                          }
                          setFocusSignal((n) => n + 1);
                        }}
                      />
                    ) : null}
                  </div>
                );
              })}
            </div>
          </main>

          {/* Soft fade behind the pinned liquid-glass composer */}
          <div
            aria-hidden="true"
            className="pointer-events-none fixed inset-x-0 bottom-0 z-10 h-44 bg-gradient-to-t from-[#200C0D]/42 via-[#200C0D]/16 to-transparent"
          />

          {/* Same exact liquid-glass oxblood composer pinned over the permanent meadow */}
          <div className="fixed inset-x-0 bottom-0 z-20 px-3 pb-[max(0.5rem,env(safe-area-inset-bottom))] pt-3 sm:px-7 sm:pb-6">
            <div className="mx-auto max-w-[1000px]">
              <FrostedComposer
                value={prompt}
                onChange={setPrompt}
                onSubmit={() => submitPrompt()}
                onAttachClick={() => fileRef.current?.click()}
                attachmentName={attachment?.name ?? null}
                onClearAttachment={() => setAttachment(null)}
                modelLabel={modelName === "DeepSeek" ? "DeepSeek" : `DeepSeek · ${modelName}`}
                menuItems={composerMenuItems}
                menuPlacement="up"
                submitting={loading}
                error={null}
                focusSignal={focusSignal}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
