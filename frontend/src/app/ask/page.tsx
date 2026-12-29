"use client";

import {
  AlertCircle,
  Check,
  CheckCircle2,
  ChevronRight,
  Clock,
  Copy,
  Database,
  Download,
  FileText,
  FileUp,
  FlaskConical,
  GitBranch,
  MessageSquarePlus,
  Settings,
  Sigma,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useRef, useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { WorkspaceDrawer, type DrawerTab } from "@/components/WorkspaceDrawer";
import { FrostedComposer } from "@/components/ui/ruixen-moon-chat";
import { API_BASE, ApiError, apiFetch, type ExportResult, type RunSummary } from "@/lib/api";
import { useSession } from "@/lib/session";

interface AskResponse {
  outcome: "verified" | "needs_clarification";
  run_id?: string;
  contract_id?: string;
  adapter?: string;
  status?: "PROVED_SCOPED" | "TESTED_SNAPSHOT" | "DISPROVED" | "UNKNOWN" | "REJECTED";
  state?: string;
  private_mode?: boolean;
  predicate?: string;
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
    decision: string;
    egress_allowed: boolean;
    policy_version: number;
    reason_codes: string[];
  };
}

interface Turn {
  id: string;
  prompt: string;
  attachmentName?: string;
  response: AskResponse;
}

const SAMPLE_GHCN_CSV = `station_id,obs_date,element,value,qflag
USW00001,2024-07-15,TMAX,325,
USW00002,2024-07-15,TMAX,290,
USW00003,2024-07-15,TMAX,,
USW00004,2024-07-15,TMAX,490,X`;

const QUICK_PROMPTS = [
  {
    label: "Check an equation",
    prompt: "Verify (x² − a²)/(x − a) = b with answer x = b − a",
  },
  {
    label: "Analyze data",
    prompt: "What fraction of stations exceeded 30°C on 2024-07-15?",
    attachCsv: SAMPLE_GHCN_CSV,
    attachName: "ghcn-sample.csv",
  },
  {
    label: "Verify an answer",
    prompt: "Check x² = 4 with answer x = 2",
  },
  {
    label: "Compare cases",
    prompt: "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution",
  },
];

const CHECK_STAGES = [
  "Understanding your request…",
  "Checking your answer…",
  "Validating evidence…",
];

function renderInlineText(text: string): React.ReactNode {
  const parts = text.split(/(`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-[var(--surface-subtle)] px-1.5 py-0.5 font-mono text-[0.9em] text-[var(--ink)]"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return <span key={idx}>{part}</span>;
  });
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
    <div className="border-t border-[var(--line)] first:border-t-0">
      <button
        type="button"
        onClick={() => setOpen((v) => !v)}
        className="flex w-full items-center justify-between gap-2 py-3 text-left text-sm text-[var(--ink-secondary)] hover:text-[var(--ink)]"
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
  onSuggestion,
}: {
  response: AskResponse;
  token: string | null;
  workspaceId: string | null;
  onFollowUp: (prefill?: string) => void;
  onSuggestion: (text: string) => void;
}) {
  const [copied, setCopied] = useState(false);
  const [exporting, setExporting] = useState(false);

  const handleCopy = async () => {
    const parts = [response.headline, "", response.summary];
    if (response.counterexample_text) parts.push("", `Counterexample: ${response.counterexample_text}`);
    if (response.corrected_cases?.length) parts.push("", "Corrected answer:", ...response.corrected_cases.map((c) => `  ${c}`));
    await navigator.clipboard.writeText(parts.join("\n"));
    setCopied(true);
    setTimeout(() => setCopied(false), 1800);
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
      const dl = await fetch(`${API_BASE}${exp.download_url}`, {
        headers: {
          Authorization: `Bearer ${token}`,
          "X-Workspace-Id": workspaceId,
        },
      });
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

  if (response.outcome === "needs_clarification") {
    return (
      <div className="space-y-4 rounded-2xl border border-[#281110]/10 bg-[#FCF9F9]/88 p-6 shadow-[0_18px_50px_rgba(32,12,13,0.14)] backdrop-blur-xl">
        <div className="inline-flex items-center gap-2 text-xs font-medium text-[var(--ink-muted)]">
          <BrandMark size={16} />
          <span>Axiara needs a bit more detail</span>
        </div>
        <h2 className="heading-balance text-xl font-semibold tracking-tight text-[var(--ink)]">{response.headline}</h2>
        <p className="body-pretty text-[15px] leading-relaxed text-[var(--ink-secondary)]">
          {renderInlineText(response.summary)}
        </p>
        {response.suggestions && response.suggestions.length > 0 && (
          <div className="flex flex-wrap gap-2 pt-1">
            {response.suggestions.map((s) => (
              <button
                key={s}
                type="button"
                onClick={() => onSuggestion(s)}
                className="btn-press rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-3.5 py-1.5 text-left text-xs text-[var(--ink-secondary)] hover:border-[var(--ink)] hover:text-[var(--ink)]"
              >
                {s}
              </button>
            ))}
          </div>
        )}
      </div>
    );
  }

  const isProved = response.status === "PROVED_SCOPED";
  const isTested = response.status === "TESTED_SNAPSHOT";
  const isDisproved = response.status === "DISPROVED";

  return (
    <div className="space-y-5 rounded-2xl border border-[#281110]/10 bg-[#FCF9F9]/88 p-6 shadow-[0_18px_50px_rgba(32,12,13,0.14)] backdrop-blur-xl">
      {/* Calm verdict line */}
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="inline-flex items-center gap-2 text-xs font-medium text-[var(--ink-muted)]">
          <BrandMark size={16} />
          <span>Verification complete</span>
        </div>
        <span
          className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${
            isProved
              ? "border-[var(--proved-border)] bg-[var(--proved-bg)] text-[var(--proved)]"
              : isTested
                ? "border-[var(--tested-border)] bg-[var(--tested-bg)] text-[var(--tested)]"
                : isDisproved
                  ? "border-[var(--disproved-border)] bg-[var(--disproved-bg)] text-[var(--disproved)]"
                  : "border-[var(--unknown-border)] bg-[var(--unknown-bg)] text-[var(--unknown)]"
          }`}
        >
          {isProved && <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />}
          {isTested && <FlaskConical className="h-3.5 w-3.5" aria-hidden="true" />}
          {isDisproved && <AlertCircle className="h-3.5 w-3.5" aria-hidden="true" />}
          {isProved
            ? "Verified"
            : isTested
              ? "Data checked"
              : isDisproved
                ? "Issue found"
                : "Inconclusive"}
        </span>
      </div>

      {/* Headline & Human Summary */}
      <div className="space-y-2">
        <h2 className="heading-balance text-2xl font-semibold leading-snug tracking-tight text-[var(--ink)]">
          {response.headline}
        </h2>
        <p className="body-pretty text-[15px] leading-relaxed text-[var(--ink-secondary)]">
          {renderInlineText(response.summary)}
        </p>
      </div>

      {/* Counterexample callout */}
      {response.counterexample_text && (
        <div className="rounded-xl border border-[var(--disproved-border)] bg-[var(--disproved-bg)] p-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-[var(--disproved)]">Counterexample found</p>
          <p className="body-pretty mt-1.5 text-sm leading-relaxed text-[var(--ink)]">{response.counterexample_text}</p>
        </div>
      )}

      {/* Corrected Answer */}
      {response.corrected_cases && response.corrected_cases.length > 0 && (
        <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] p-4">
          <p className="text-xs font-semibold uppercase tracking-wider text-[var(--ink-muted)]">Corrected answer</p>
          <ul className="mt-2 space-y-1.5 font-mono text-sm text-[var(--ink)]">
            {response.corrected_cases.map((line) => (
              <li key={line}>{line}</li>
            ))}
          </ul>
        </div>
      )}

      {/* Progressive Disclosure Accordions */}
      <div className="rounded-xl border border-[var(--line)] bg-[var(--surface)] px-4">
        <Disclosure
          title="View verification evidence"
          meta={response.evidence?.obligations?.length ? `${response.evidence.obligations.length} checks` : response.status}
        >
          <div className="space-y-3">
            {response.evidence?.obligations && response.evidence.obligations.length > 0 && (
              <ul className="space-y-1.5">
                {response.evidence.obligations.map((obl) => (
                  <li key={obl.obligation} className="flex flex-wrap items-center justify-between gap-2 rounded bg-[var(--surface-subtle)] px-3 py-1.5 font-mono text-[11px]">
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
            <div className="space-y-1 font-mono text-[11px] text-[var(--ink-muted)]">
              {response.evidence?.checker_version && <p>Engine: {response.evidence.checker_version}</p>}
              {response.evidence?.content_hash && <p className="break-all">Evidence hash: {response.evidence.content_hash}</p>}
              {response.evidence?.manifest_signature && (
                <p className="break-all">Signature: {response.evidence.manifest_signature.slice(0, 40)}…</p>
              )}
              {response.run_id && (
                <p className="pt-1">
                  <Link href={`/runs/${response.run_id}`} className="text-[var(--accent)] hover:underline">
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
              ? `Only an approved minimal projection left your workspace (policy v${response.privacy.policy_version}).`
              : `Nothing left your workspace. Decision: ${response.privacy?.decision ?? "LOCAL_ONLY"} (policy v${response.privacy?.policy_version ?? 1}).`}
          </p>
        </Disclosure>
      </div>

      {/* Subtle Action Buttons */}
      <div className="flex flex-wrap items-center gap-2 pt-1">
        <button
          type="button"
          onClick={handleCopy}
          className="btn-press inline-flex h-9 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-medium text-[var(--ink-secondary)] hover:border-[var(--line-strong)] hover:text-[var(--ink)]"
        >
          {copied ? <Check className="h-3.5 w-3.5 text-[var(--proved)]" aria-hidden="true" /> : <Copy className="h-3.5 w-3.5" aria-hidden="true" />}
          {copied ? "Copied" : "Copy answer"}
        </button>
        {response.run_id && (
          <button
            type="button"
            disabled={exporting}
            onClick={handleExport}
            className="btn-press inline-flex h-9 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-medium text-[var(--ink-secondary)] hover:border-[var(--line-strong)] hover:text-[var(--ink)] disabled:opacity-60"
          >
            <Download className="h-3.5 w-3.5" aria-hidden="true" />
            {exporting ? "Exporting…" : "Export report"}
          </button>
        )}
        <button
          type="button"
          onClick={() =>
            onFollowUp(
              response.corrected_cases?.length
                ? "Verify (x² − a²)/(x − a) = b: if b ≠ 2a then x = b − a; if b = 2a then no solution"
                : "",
            )
          }
          className="btn-press inline-flex h-9 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3.5 text-xs font-medium text-[var(--ink-secondary)] hover:border-[var(--line-strong)] hover:text-[var(--ink)]"
        >
          <MessageSquarePlus className="h-3.5 w-3.5" aria-hidden="true" />
          {response.corrected_cases?.length ? "Verify corrected answer" : "Ask a follow-up"}
        </button>
      </div>
    </div>
  );
}

export default function AxiaraHomePage() {
  const { token, workspaceId, ensureSession } = useSession();
  const [prompt, setPrompt] = useState("");
  const [privateMode, setPrivateMode] = useState(true);
  const [attachment, setAttachment] = useState<{ name: string; content: string } | null>(null);
  const [turns, setTurns] = useState<Turn[]>([]);
  const [loading, setLoading] = useState(false);
  const [stageIdx, setStageIdx] = useState(0);
  const [errorMsg, setErrorMsg] = useState<string | null>(null);
  const [recentRuns, setRecentRuns] = useState<RunSummary[]>([]);
  const [drawerOpen, setDrawerOpen] = useState(false);
  const [drawerTab, setDrawerTab] = useState<DrawerTab>("history");

  const fileRef = useRef<HTMLInputElement>(null);
  const bottomRef = useRef<HTMLDivElement>(null);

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

  // Load recent work silently if already authenticated
  useEffect(() => {
    if (!token || !workspaceId) return;
    apiFetch<{ runs: RunSummary[] }>("/v1/runs", { token, workspaceId })
      .then((d) => setRecentRuns(d.runs.slice(0, 25)))
      .catch(() => {
        // non-blocking
      });
  }, [token, workspaceId, turns.length]);

  const openDrawer = (tab: DrawerTab) => {
    setDrawerTab(tab);
    setDrawerOpen(true);
    if (tab === "history") void loadRuns();
  };

  useEffect(() => {
    if (!loading) {
      setStageIdx(0);
      return;
    }
    const t = setInterval(() => setStageIdx((i) => (i + 1) % CHECK_STAGES.length), 850);
    return () => clearInterval(t);
  }, [loading]);

  const submitPrompt = async (overrideText?: string, overrideAttach?: { name: string; content: string } | null) => {
    const text = (overrideText ?? prompt).trim();
    const file = overrideAttach !== undefined ? overrideAttach : attachment;
    if (!text && !file) return;

    setErrorMsg(null);
    setLoading(true);
    setPrompt("");
    setAttachment(null);

    try {
      let sess = await ensureSession();
      let res: AskResponse;
      try {
        res = await apiFetch<AskResponse>("/v1/ask", {
          method: "POST",
          token: sess.token,
          workspaceId: sess.workspaceId,
          body: {
            prompt: text || `Analyze ${file?.name}`,
            attachment_content: file?.content || undefined,
            attachment_name: file?.name || undefined,
            private_mode: privateMode,
          },
        });
      } catch (firstErr) {
        if (firstErr instanceof ApiError && (firstErr.status === 401 || firstErr.status === 403)) {
          sess = await ensureSession(true);
          res = await apiFetch<AskResponse>("/v1/ask", {
            method: "POST",
            token: sess.token,
            workspaceId: sess.workspaceId,
            body: {
              prompt: text || `Analyze ${file?.name}`,
              attachment_content: file?.content || undefined,
              attachment_name: file?.name || undefined,
              private_mode: privateMode,
            },
          });
        } else {
          throw firstErr;
        }
      }
      setTurns((prev) => [
        ...prev,
        {
          id: `${Date.now()}`,
          prompt: text || `Analyze ${file?.name}`,
          attachmentName: file?.name,
          response: res,
        },
      ]);
    } catch (err) {
      setErrorMsg(err instanceof Error ? err.message : "Something went wrong while verifying.");
      setPrompt(text);
      if (file) setAttachment(file);
    } finally {
      setLoading(false);
    }
  };

  const handleFileChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const f = e.target.files?.[0];
    if (!f) return;
    const reader = new FileReader();
    reader.onload = () => {
      setAttachment({ name: f.name, content: String(reader.result || "") });
    };
    reader.readAsText(f);
    e.target.value = "";
  };

  useEffect(() => {
    if (turns.length > 0 || loading) {
      bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
    }
  }, [turns.length, loading]);

  const hasConversation = turns.length > 0 || loading;

  const quickActions = [
    {
      label: "Check an equation",
      icon: <Sigma className="h-3.5 w-3.5" aria-hidden="true" />,
      onClick: () => submitPrompt(QUICK_PROMPTS[0].prompt),
    },
    {
      label: "Analyze data",
      icon: <Database className="h-3.5 w-3.5" aria-hidden="true" />,
      onClick: () => {
        const q = QUICK_PROMPTS[1];
        if (q.attachCsv && q.attachName) {
          submitPrompt(q.prompt, { name: q.attachName, content: q.attachCsv });
        } else {
          submitPrompt(q.prompt);
        }
      },
    },
    {
      label: "Verify an answer",
      icon: <CheckCircle2 className="h-3.5 w-3.5" aria-hidden="true" />,
      onClick: () => submitPrompt(QUICK_PROMPTS[2]?.prompt ?? QUICK_PROMPTS[0].prompt),
    },
    {
      label: "Compare cases",
      icon: <GitBranch className="h-3.5 w-3.5" aria-hidden="true" />,
      onClick: () => submitPrompt(QUICK_PROMPTS[3]?.prompt ?? QUICK_PROMPTS[0].prompt),
    },
    {
      label: "Upload CSV",
      icon: <FileUp className="h-3.5 w-3.5" aria-hidden="true" />,
      onClick: () => fileRef.current?.click(),
    },
  ];

  const resetChat = () => {
    setTurns([]);
    setErrorMsg(null);
    setPrompt("");
    setAttachment(null);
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
        className="pointer-events-none fixed inset-0 z-0 bg-[linear-gradient(180deg,rgba(247,243,242,0.06)_0%,transparent_46%,rgba(32,12,13,0.34)_72%,rgba(32,12,13,0.78)_100%)]"
      />

      {/* Floating frosted sidebar drawer for History & Settings */}
      <WorkspaceDrawer
        open={drawerOpen}
        tab={drawerTab}
        onTabChange={(next) => {
          setDrawerTab(next);
          if (next === "history") void loadRuns();
        }}
        onClose={() => setDrawerOpen(false)}
        onNewCheck={resetChat}
        runs={recentRuns}
        onRefreshRuns={() => void loadRuns()}
        privateMode={privateMode}
        onTogglePrivate={() => setPrivateMode((v) => !v)}
        workspaceId={workspaceId}
      />

      {/* Permanent floating header — identical before and after sending */}
      <header className="fixed inset-x-0 top-0 z-30">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-5 py-4">
          <Link
            href="/"
            className="inline-flex items-center gap-2 text-[15px] font-medium tracking-tight text-[var(--ink)]"
          >
            <BrandMark size={19} />
            <span>Axiara</span>
          </Link>

          <div className="flex items-center gap-2">
            {hasConversation && (
              <button
                type="button"
                onClick={resetChat}
                className="btn-press inline-flex h-8.5 items-center rounded-full border border-[#281110]/14 bg-[#FCF9F9]/58 px-3.5 text-xs font-medium text-[var(--ink)] backdrop-blur-md hover:bg-[#FCF9F9]/84"
              >
                New check
              </button>
            )}
            <button
              type="button"
              onClick={() => openDrawer("history")}
              className="btn-press inline-flex h-8.5 items-center gap-1.5 rounded-full border border-[#281110]/14 bg-[#FCF9F9]/58 px-3.5 text-xs font-medium text-[var(--ink)] backdrop-blur-md hover:bg-[#FCF9F9]/84"
            >
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              History
            </button>
            <button
              type="button"
              onClick={() => openDrawer("settings")}
              aria-label="Open settings"
              className="btn-press inline-flex h-8.5 items-center gap-1.5 rounded-full border border-[#281110]/14 bg-[#FCF9F9]/58 px-3.5 text-xs font-medium text-[var(--ink)] backdrop-blur-md hover:bg-[#FCF9F9]/84"
            >
              <Settings className="h-3.5 w-3.5" aria-hidden="true" />
              Settings
            </button>
          </div>
        </div>
      </header>

      {/* Main stage floating over the permanent plain meadow artwork */}
      {!hasConversation ? (
        <main className="relative z-10 flex min-h-screen w-full flex-col items-center justify-center px-4 pt-20 pb-[12vh] sm:px-6">
          <div className="w-full max-w-3xl">
            <div className="mb-7 text-center">
              <div className="mb-3 inline-flex items-center justify-center gap-2 text-sm font-medium text-[#281110]">
                <BrandMark size={24} />
                <span>Axiara</span>
              </div>
              <h1 className="text-[clamp(1.85rem,3.6vw,2.7rem)] font-semibold tracking-[-0.035em] text-[#281110]">
                What would you like to verify?
              </h1>
              <p className="mt-2 text-sm font-medium text-[#4A2829]">
                Ask in plain English — isolated engines verify the answer.
              </p>
            </div>

            <FrostedComposer
              value={prompt}
              onChange={setPrompt}
              onSubmit={() => submitPrompt()}
              onAttachClick={() => fileRef.current?.click()}
              attachmentName={attachment?.name ?? null}
              onClearAttachment={() => setAttachment(null)}
              privateMode={privateMode}
              onTogglePrivate={() => setPrivateMode((v) => !v)}
              submitting={loading}
              error={errorMsg}
              quickActions={quickActions}
            />
          </div>
        </main>
      ) : (
        <>
          <main className="relative z-10 mx-auto flex min-h-screen w-full max-w-[780px] flex-col px-4 pt-24 pb-56 sm:px-5">
            <div className="flex flex-col gap-7">
              {turns.map((turn) => (
                <div key={turn.id} className="space-y-4">
                  <div className="flex justify-end">
                    <div className="max-w-[85%] rounded-2xl border border-[#F8EDED]/16 bg-[#281110]/84 px-4 py-3 text-[15px] leading-relaxed text-[#F8EDED] shadow-[0_12px_32px_rgba(20,7,8,0.22)] backdrop-blur-md">
                      <p>{turn.prompt}</p>
                      {turn.attachmentName && (
                        <p className="mt-1.5 inline-flex items-center gap-1 font-mono text-[11px] text-[#E2A187]">
                          <FileText className="h-3 w-3" aria-hidden="true" />
                          {turn.attachmentName}
                        </p>
                      )}
                    </div>
                  </div>

                  <ResultCard
                    response={turn.response}
                    token={token}
                    workspaceId={workspaceId}
                    onFollowUp={(prefill) => {
                      if (prefill) {
                        submitPrompt(prefill);
                      } else {
                        setPrompt("");
                      }
                    }}
                    onSuggestion={(s) => submitPrompt(s)}
                  />
                </div>
              ))}

              {loading && (
                <div className="inline-flex w-fit items-center gap-2.5 rounded-full border border-[#281110]/10 bg-[#FCF9F9]/84 px-4 py-2 text-sm text-[var(--ink)] shadow-sm backdrop-blur-md">
                  <span className="animate-pulse-soft inline-flex">
                    <BrandMark size={16} />
                  </span>
                  <span>{CHECK_STAGES[stageIdx]}</span>
                </div>
              )}

              <div ref={bottomRef} />
            </div>
          </main>

          {/* Same exact frosted oxblood composer pinned over the dark meadow */}
          <div className="fixed inset-x-0 bottom-0 z-20 px-4 pb-5 pt-3 sm:px-5">
            <div className="mx-auto max-w-[780px]">
              <FrostedComposer
                value={prompt}
                onChange={setPrompt}
                onSubmit={() => submitPrompt()}
                onAttachClick={() => fileRef.current?.click()}
                attachmentName={attachment?.name ?? null}
                onClearAttachment={() => setAttachment(null)}
                privateMode={privateMode}
                onTogglePrivate={() => setPrivateMode((v) => !v)}
                submitting={loading}
                error={errorMsg}
              />
            </div>
          </div>
        </>
      )}
    </div>
  );
}
