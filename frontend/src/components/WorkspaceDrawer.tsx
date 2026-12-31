"use client";

import {
  ArrowUpRight,
  Check,
  Clock,
  Copy,
  MessageSquare,
  Pencil,
  Plus,
  RefreshCw,
  Search,
  Settings,
  Trash2,
  X,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useMemo, useRef, useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { apiFetch, type ConversationSummary, type RunSummary, type WorkspaceSettings } from "@/lib/api";
import { useSession } from "@/lib/session";

export type DrawerTab = "history" | "settings";
type HistoryMode = "conversations" | "checks";

interface WorkspaceDrawerProps {
  open: boolean;
  tab: DrawerTab;
  onTabChange: (tab: DrawerTab) => void;
  onClose: () => void;
  onNewCheck: () => void;
  runs: RunSummary[];
  onRefreshRuns?: () => void;
  conversations: ConversationSummary[];
  conversationsState?: "loading" | "ok" | "unavailable" | "error";
  activeConversationId?: string | null;
  onSelectConversation?: (id: string) => void;
  onRenameConversation?: (id: string, title: string) => Promise<void>;
  onDeleteConversation?: (id: string) => Promise<void>;
  onRefreshConversations?: () => void;
  onModelChange?: (model: string) => void;
  workspaceId: string | null;
}

const FILTERS = [
  { id: "ALL", label: "All" },
  { id: "PROVED_SCOPED", label: "Verified" },
  { id: "DISPROVED", label: "Issue found" },
  { id: "TESTED_SNAPSHOT", label: "Data checked" },
  { id: "UNKNOWN", label: "Inconclusive" },
] as const;

function statusLabel(status: string | null | undefined, fallback = ""): string {
  switch (status) {
    case "PROVED_SCOPED":
      return "Verified";
    case "DISPROVED":
      return "Issue found";
    case "TESTED_SNAPSHOT":
      return "Data checked";
    case "UNKNOWN":
      return "Inconclusive";
    case "REJECTED":
      return "Rejected";
    case "CHAT":
      return "Chat";
    case "NEEDS_CLARIFICATION":
      return "Needs info";
    default:
      return fallback;
  }
}

function groupLabel(iso: string): "Today" | "Yesterday" | "Previous 7 days" | "Older" {
  const ts = new Date(iso).getTime();
  if (!Number.isFinite(ts)) return "Older";
  const now = new Date();
  const startToday = new Date(now.getFullYear(), now.getMonth(), now.getDate()).getTime();
  const dayMs = 86_400_000;
  if (ts >= startToday) return "Today";
  if (ts >= startToday - dayMs) return "Yesterday";
  if (ts >= startToday - 7 * dayMs) return "Previous 7 days";
  return "Older";
}

const GROUP_ORDER: Array<"Today" | "Yesterday" | "Previous 7 days" | "Older"> = [
  "Today",
  "Yesterday",
  "Previous 7 days",
  "Older",
];

/**
 * Floating frosted side drawer inside /ask housing Conversation History (ChatGPT/Claude style),
 * individual verification checks, and Workspace Settings.
 */
export function WorkspaceDrawer({
  open,
  tab,
  onTabChange,
  onClose,
  onNewCheck,
  runs,
  onRefreshRuns,
  conversations,
  conversationsState = "ok",
  activeConversationId = null,
  onSelectConversation,
  onRenameConversation,
  onDeleteConversation,
  onRefreshConversations,
  onModelChange,
  workspaceId,
}: WorkspaceDrawerProps) {
  const { token, email, workspaces, selectWorkspace, refreshWorkspaces, signOut } = useSession();
  const drawerRef = useRef<HTMLElement>(null);
  const closeRef = useRef(onClose);
  closeRef.current = onClose;
  const editingIdRef = useRef<string | null>(null);
  const confirmDeleteIdRef = useRef<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const previous = document.activeElement instanceof HTMLElement ? document.activeElement : null;
    const drawer = drawerRef.current;
    const focusable = () => Array.from(drawer?.querySelectorAll<HTMLElement>(
      'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])',
    ) ?? []).filter((element) => element.getClientRects().length > 0);
    (focusable()[0] ?? drawer)?.focus();
    const handleKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        event.preventDefault();
        if (editingIdRef.current) {
          setEditingId(null);
        } else if (confirmDeleteIdRef.current) {
          setConfirmDeleteId(null);
        } else {
          closeRef.current();
        }
        return;
      }
      if (event.key !== "Tab") return;
      const items = focusable();
      if (!items.length) { event.preventDefault(); drawer?.focus(); return; }
      const first = items[0];
      const last = items[items.length - 1];
      if (event.shiftKey && (document.activeElement === first || !drawer?.contains(document.activeElement))) {
        event.preventDefault(); last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !drawer?.contains(document.activeElement))) {
        event.preventDefault(); first.focus();
      }
    };
    document.addEventListener("keydown", handleKey);
    return () => { document.removeEventListener("keydown", handleKey); previous?.focus(); };
  }, [open]);
  const [historyMode, setHistoryMode] = useState<HistoryMode>("conversations");
  const [filter, setFilter] = useState<string>("ALL");
  const [search, setSearch] = useState("");
  const [editingId, setEditingId] = useState<string | null>(null);
  const [editingTitle, setEditingTitle] = useState("");
  const [confirmDeleteId, setConfirmDeleteId] = useState<string | null>(null);
  editingIdRef.current = editingId;
  confirmDeleteIdRef.current = confirmDeleteId;
  const [actionBusy, setActionBusy] = useState(false);
  const [actionError, setActionError] = useState<string | null>(null);

  const [wsSettings, setWsSettings] = useState<WorkspaceSettings | null>(null);
  const [settingsState, setSettingsState] = useState<"idle" | "loading" | "ok" | "error">("idle");
  const [settingsError, setSettingsError] = useState<string | null>(null);
  const [settingsNotice, setSettingsNotice] = useState<string | null>(null);
  const [wsNameDraft, setWsNameDraft] = useState("");
  const [savingSettings, setSavingSettings] = useState(false);
  const [copiedWsId, setCopiedWsId] = useState(false);
  const onModelChangeRef = useRef(onModelChange);
  onModelChangeRef.current = onModelChange;

  const loadSettings = useCallback(async () => {
    if (!token || !workspaceId) return;
    setSettingsState("loading");
    setSettingsError(null);
    try {
      const data = await apiFetch<WorkspaceSettings>("/v1/settings", { token, workspaceId });
      setWsSettings(data);
      setWsNameDraft(data.workspace.name);
      setSettingsState("ok");
      if (data.llm.model) onModelChangeRef.current?.(data.llm.model);
    } catch (e) {
      setSettingsState("error");
      setSettingsError(e instanceof Error ? e.message : "Could not load settings.");
    }
  }, [token, workspaceId]);

  useEffect(() => {
    if (open && tab === "settings" && token && workspaceId) {
      void loadSettings();
    }
  }, [open, tab, token, workspaceId, loadSettings]);

  const canManage = wsSettings
    ? ["owner", "admin"].includes(wsSettings.workspace.role)
    : false;

  const patchSettings = async (body: { name?: string; llm_model?: string }, notice: string) => {
    if (!token || !workspaceId) return;
    setSavingSettings(true);
    setSettingsError(null);
    setSettingsNotice(null);
    try {
      const res = await apiFetch<{
        workspace: WorkspaceSettings["workspace"];
        llm: WorkspaceSettings["llm"];
      }>("/v1/settings", { method: "PATCH", token, workspaceId, body });
      setWsSettings((prev) => (prev ? { ...prev, workspace: res.workspace, llm: res.llm } : prev));
      setWsNameDraft(res.workspace.name);
      if (res.llm.model) onModelChangeRef.current?.(res.llm.model);
      if (body.name !== undefined) void refreshWorkspaces();
      setSettingsNotice(notice);
      setTimeout(() => setSettingsNotice((cur) => (cur === notice ? null : cur)), 2000);
    } catch (e) {
      setSettingsError(e instanceof Error ? e.message : "Save failed.");
    } finally {
      setSavingSettings(false);
    }
  };

  const updateShieldPolicy = async (
    patch: Partial<{
      allow_external_inference: boolean;
      allow_public_chat: boolean;
      allow_exact_math_coefficients: boolean;
      allow_abstract_sql_schema: boolean;
      retention_days: number;
    }>,
  ) => {
    if (!token || !workspaceId || !wsSettings?.shield) return;
    const cur = wsSettings.shield;
    const next = {
      allow_external_inference: patch.allow_external_inference ?? cur.allow_external_inference,
      allow_public_chat: patch.allow_public_chat ?? cur.allow_public_chat,
      allow_exact_math_coefficients:
        patch.allow_exact_math_coefficients ?? Boolean(cur.allow_exact_math_coefficients),
      allow_abstract_sql_schema:
        patch.allow_abstract_sql_schema ?? Boolean(cur.allow_abstract_sql_schema),
      allowed_classifications:
        cur.allowed_classifications && cur.allowed_classifications.length > 0
          ? cur.allowed_classifications
          : ["public"],
      retention_days: patch.retention_days ?? cur.retention_days ?? 365,
    };
    setSavingSettings(true);
    setSettingsError(null);
    setSettingsNotice(null);
    try {
      const saved = await apiFetch<{ version: number }>("/v1/privacy/policy", {
        method: "PUT",
        token,
        workspaceId,
        body: next,
      });
      setWsSettings((prev) =>
        prev
          ? {
              ...prev,
              shield: {
                ...next,
                policy_version: saved.version,
              },
            }
          : prev,
      );
      setSettingsNotice(`Policy v${saved.version} saved`);
      setTimeout(() => setSettingsNotice(null), 2000);
    } catch (e) {
      setSettingsError(e instanceof Error ? e.message : "Policy save failed.");
    } finally {
      setSavingSettings(false);
    }
  };

  useEffect(() => {
    if (!open) {
      setEditingId(null);
      setConfirmDeleteId(null);
      setActionError(null);
    }
  }, [open]);

  const filteredRuns =
    filter === "ALL" ? runs : runs.filter((r) => r.result_status === filter);

  const groupedConversations = useMemo(() => {
    const q = search.trim().toLowerCase();
    const matches = q
      ? conversations.filter(
          (c) =>
            c.title.toLowerCase().includes(q) ||
            (c.last_preview || "").toLowerCase().includes(q),
        )
      : conversations;
    const map = new Map<(typeof GROUP_ORDER)[number], ConversationSummary[]>();
    for (const c of matches) {
      const label = groupLabel(c.updated_at);
      const list = map.get(label) ?? [];
      list.push(c);
      map.set(label, list);
    }
    return GROUP_ORDER.map((label) => ({ label, items: map.get(label) ?? [] })).filter(
      (g) => g.items.length > 0,
    );
  }, [conversations, search]);

  const submitRename = async (id: string) => {
    const next = editingTitle.trim();
    if (!next || !onRenameConversation) {
      setEditingId(null);
      return;
    }
    setActionBusy(true);
    setActionError(null);
    try {
      await onRenameConversation(id, next);
      setEditingId(null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Could not rename conversation.");
    } finally {
      setActionBusy(false);
    }
  };

  const submitDelete = async (id: string) => {
    if (!onDeleteConversation) return;
    setActionBusy(true);
    setActionError(null);
    try {
      await onDeleteConversation(id);
      setConfirmDeleteId(null);
    } catch (e) {
      setActionError(e instanceof Error ? e.message : "Could not delete conversation.");
    } finally {
      setActionBusy(false);
    }
  };

  return (
    <>
      <div
        aria-hidden={!open}
        onClick={onClose}
        className={`fixed inset-0 z-40 bg-[#200C0D]/26 backdrop-blur-[2px] transition-opacity duration-200 ${
          open ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0"
        }`}
      />

      <aside
        ref={drawerRef}
        tabIndex={-1}
        inert={!open}
        aria-hidden={!open}
        role="dialog"
        aria-modal={open}
        aria-label={tab === "history" ? "Conversation history" : "Workspace settings"}
        className={`liquid-glass-light fixed inset-y-3 left-3 z-50 flex w-[min(390px,calc(100vw-24px))] flex-col overflow-hidden rounded-[26px] text-[var(--ink)] transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          open ? "translate-x-0" : "-translate-x-[calc(100%+24px)]"
        }`}
      >
        <div className="flex items-center justify-between gap-2 border-b border-[var(--line)] px-4 py-3.5">
          <div className="inline-flex items-center gap-2 text-sm font-medium text-[var(--ink)]">
            <BrandMark size={17} />
            <span>Axiara</span>
          </div>

          <div className="flex items-center gap-1">
            <button
              type="button"
              onClick={() => {
                onNewCheck();
                onClose();
              }}
              className="btn-press liquid-glass-pill inline-flex h-8 items-center gap-1 rounded-full px-3 text-xs font-medium text-[var(--ink)]"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              New chat
            </button>
            <button
              type="button"
              onClick={onClose}
              aria-label="Close panel"
              className="inline-flex h-8 w-8 items-center justify-center rounded-full text-[var(--ink-muted)] hover:bg-[var(--surface-subtle)] hover:text-[var(--ink)]"
            >
              <X className="h-4 w-4" aria-hidden="true" />
            </button>
          </div>
        </div>

        <div className="flex items-center gap-6 border-b border-[var(--line)] px-4" role="tablist">
          <button
            type="button"
            role="tab"
            aria-selected={tab === "history"}
            onClick={() => onTabChange("history")}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-medium transition-colors ${
              tab === "history"
                ? "border-[var(--accent)] text-[var(--ink)]"
                : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink)]"
            }`}
          >
            <Clock className="h-3.5 w-3.5" aria-hidden="true" />
            History
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={tab === "settings"}
            onClick={() => onTabChange("settings")}
            className={`-mb-px inline-flex items-center gap-1.5 border-b-2 py-2.5 text-xs font-medium transition-colors ${
              tab === "settings"
                ? "border-[var(--accent)] text-[var(--ink)]"
                : "border-transparent text-[var(--ink-muted)] hover:text-[var(--ink)]"
            }`}
          >
            <Settings className="h-3.5 w-3.5" aria-hidden="true" />
            Settings
          </button>
        </div>

        <div className="flex-1 overflow-y-auto p-4">
          {tab === "history" ? (
            <div className="space-y-4">
              {/* Sub-switcher: Conversations vs Verification Checks */}
              <div className="flex items-center justify-between gap-2">
                <div className="inline-flex rounded-full border border-[var(--line)] bg-white/40 p-0.5 text-[11px] font-medium">
                  <button
                    type="button"
                    onClick={() => setHistoryMode("conversations")}
                    className={`rounded-full px-3 py-1 transition-colors ${
                      historyMode === "conversations"
                        ? "bg-[var(--ink)] text-white"
                        : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Chats
                  </button>
                  <button
                    type="button"
                    onClick={() => setHistoryMode("checks")}
                    className={`rounded-full px-3 py-1 transition-colors ${
                      historyMode === "checks"
                        ? "bg-[var(--ink)] text-white"
                        : "text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                    }`}
                  >
                    Checks ({runs.length})
                  </button>
                </div>

                {(historyMode === "conversations" ? onRefreshConversations : onRefreshRuns) && (
                  <button
                    type="button"
                    onClick={historyMode === "conversations" ? onRefreshConversations : onRefreshRuns}
                    className="inline-flex items-center gap-1 text-xs text-[var(--ink-muted)] hover:text-[var(--ink)]"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden="true" />
                    Refresh
                  </button>
                )}
              </div>

              {actionError && (
                <p className="rounded-lg border border-[var(--disproved-border)] bg-[var(--disproved-bg)] px-3 py-2 text-xs text-[var(--disproved)]">
                  {actionError}
                </p>
              )}

              {historyMode === "conversations" ? (
                <div className="space-y-3">
                  <label className="relative block">
                    <span className="sr-only">Search conversations</span>
                    <Search
                      className="pointer-events-none absolute left-3 top-1/2 h-3.5 w-3.5 -translate-y-1/2 text-[var(--ink-muted)]"
                      aria-hidden="true"
                    />
                    <input
                      type="search"
                      value={search}
                      onChange={(e) => setSearch(e.target.value)}
                      placeholder="Search chats…"
                      className="h-8.5 w-full rounded-full border border-[var(--line)] bg-white/55 pl-8 pr-3 text-xs text-[var(--ink)] placeholder:text-[var(--ink-muted)] focus:border-[var(--accent)] focus:outline-none"
                    />
                  </label>

                  {conversationsState === "loading" ? (
                    <p className="py-10 text-center text-xs text-[var(--ink-muted)]">Loading conversations…</p>
                  ) : conversationsState === "unavailable" ? (
                    <p className="py-8 text-center text-xs leading-relaxed text-[var(--ink-muted)]">
                      Conversation history is not available in this deployment yet. Apply the latest database migration to enable saved chats.
                    </p>
                  ) : conversationsState === "error" ? (
                    <div className="space-y-2 py-8 text-center text-xs text-[var(--disproved)]">
                      <p>Couldn&apos;t load conversation history.</p>
                      {onRefreshConversations && (
                        <button
                          type="button"
                          onClick={onRefreshConversations}
                          className="rounded-full border border-[var(--line-strong)] bg-white/60 px-3 py-1 text-[var(--ink)] hover:bg-white"
                        >
                          Try again
                        </button>
                      )}
                    </div>
                  ) : groupedConversations.length === 0 ? (
                    <p className="py-10 text-center text-xs leading-relaxed text-[var(--ink-muted)]">
                      {search.trim()
                        ? "No conversations match your search."
                        : "No saved conversations yet. Ask a question to start one."}
                    </p>
                  ) : (
                    <div className="space-y-4">
                      {groupedConversations.map((group) => (
                        <div key={group.label} className="space-y-1">
                          <p className="px-2 text-[10px] font-semibold uppercase tracking-wider text-[var(--ink-muted)]">
                            {group.label}
                          </p>
                          <ul className="space-y-0.5">
                            {group.items.map((c) => {
                              const isActive = c.id === activeConversationId;
                              const isEditing = editingId === c.id;
                              const isDeleting = confirmDeleteId === c.id;
                              return (
                                <li
                                  key={c.id}
                                  className={`group rounded-xl border transition-colors ${
                                    isActive
                                      ? "border-[var(--accent)]/40 bg-[var(--accent-soft)]"
                                      : "border-transparent hover:bg-white/45"
                                  }`}
                                >
                                  {isEditing ? (
                                    <form
                                      onSubmit={(e) => {
                                        e.preventDefault();
                                        void submitRename(c.id);
                                      }}
                                      className="flex items-center gap-1.5 px-2.5 py-2"
                                    >
                                      <input
                                        autoFocus
                                        value={editingTitle}
                                        disabled={actionBusy}
                                        maxLength={120}
                                        onChange={(e) => setEditingTitle(e.target.value)}
                                        className="h-7 min-w-0 flex-1 rounded-md border border-[var(--line-strong)] bg-white px-2 text-xs focus:border-[var(--accent)] focus:outline-none"
                                      />
                                      <button
                                        type="submit"
                                        disabled={actionBusy}
                                        aria-label="Save title"
                                        className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[var(--proved)] hover:bg-white"
                                      >
                                        <Check className="h-3.5 w-3.5" aria-hidden="true" />
                                      </button>
                                      <button
                                        type="button"
                                        onClick={() => setEditingId(null)}
                                        aria-label="Cancel rename"
                                        className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[var(--ink-muted)] hover:bg-white"
                                      >
                                        <X className="h-3.5 w-3.5" aria-hidden="true" />
                                      </button>
                                    </form>
                                  ) : isDeleting ? (
                                    <div className="flex items-center justify-between gap-2 px-3 py-2 text-xs">
                                      <span className="truncate text-[var(--disproved)]">Delete this chat?</span>
                                      <div className="flex shrink-0 items-center gap-1.5">
                                        <button
                                          type="button"
                                          disabled={actionBusy}
                                          onClick={() => void submitDelete(c.id)}
                                          className="rounded bg-[var(--disproved)] px-2 py-0.5 text-[11px] font-medium text-white"
                                        >
                                          Delete
                                        </button>
                                        <button
                                          type="button"
                                          onClick={() => setConfirmDeleteId(null)}
                                          className="rounded border border-[var(--line)] bg-white px-2 py-0.5 text-[11px] text-[var(--ink)]"
                                        >
                                          Cancel
                                        </button>
                                      </div>
                                    </div>
                                  ) : (
                                    <div className="flex items-center gap-1 px-2.5 py-2">
                                      <button
                                        type="button"
                                        onClick={() => {
                                          onSelectConversation?.(c.id);
                                          onClose();
                                        }}
                                        className="min-w-0 flex-1 text-left"
                                      >
                                        <div className="flex items-center gap-1.5">
                                          <MessageSquare
                                            className={`h-3.5 w-3.5 shrink-0 ${
                                              isActive ? "text-[var(--accent)]" : "text-[var(--ink-muted)]"
                                            }`}
                                            aria-hidden="true"
                                          />
                                          <span className="truncate text-xs font-medium text-[var(--ink)]">
                                            {c.title}
                                          </span>
                                        </div>
                                        <p className="mt-0.5 pl-5 text-[11px] text-[var(--ink-muted)]">
                                          {c.message_count} {c.message_count === 1 ? "turn" : "turns"}
                                          {c.last_status ? ` · ${statusLabel(c.last_status)}` : ""}
                                        </p>
                                      </button>

                                      <div className="flex shrink-0 items-center gap-0.5 opacity-0 transition-opacity focus-within:opacity-100 group-hover:opacity-100">
                                        {onRenameConversation && (
                                          <button
                                            type="button"
                                            aria-label={`Rename ${c.title}`}
                                            onClick={() => {
                                              setActionError(null);
                                              setConfirmDeleteId(null);
                                              setEditingId(c.id);
                                              setEditingTitle(c.title);
                                            }}
                                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[var(--ink-muted)] hover:bg-white/70 hover:text-[var(--ink)]"
                                          >
                                            <Pencil className="h-3 w-3" aria-hidden="true" />
                                          </button>
                                        )}
                                        {onDeleteConversation && (
                                          <button
                                            type="button"
                                            aria-label={`Delete ${c.title}`}
                                            onClick={() => {
                                              setActionError(null);
                                              setEditingId(null);
                                              setConfirmDeleteId(c.id);
                                            }}
                                            className="inline-flex h-7 w-7 items-center justify-center rounded-md text-[var(--ink-muted)] hover:bg-white/70 hover:text-[var(--disproved)]"
                                          >
                                            <Trash2 className="h-3 w-3" aria-hidden="true" />
                                          </button>
                                        )}
                                      </div>
                                    </div>
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ) : (
                <div className="space-y-4">
                  <div className="flex flex-wrap gap-1.5">
                    {FILTERS.map((f) => (
                      <button
                        key={f.id}
                        type="button"
                        onClick={() => setFilter(f.id)}
                        className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
                          filter === f.id
                            ? "bg-[var(--ink)] text-white shadow-sm"
                            : "liquid-glass-subtle text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                        }`}
                      >
                        {f.label}
                      </button>
                    ))}
                  </div>

                  {filteredRuns.length === 0 ? (
                    <p className="py-10 text-center text-xs leading-relaxed text-[var(--ink-muted)]">
                      No verification runs match yet. Submit a question or attach a CSV to get started.
                    </p>
                  ) : (
                    <ul className="divide-y divide-[var(--line)]">
                      {filteredRuns.map((r) => (
                        <li key={r.id}>
                          <Link
                            href={`/runs/view?id=${encodeURIComponent(r.id)}`}
                            onClick={onClose}
                            className="group block py-3 transition-colors"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-mono text-xs text-[var(--ink)] group-hover:text-[var(--accent)]">
                                {r.id.slice(0, 8)}
                              </span>
                              <span className="text-[11px] text-[var(--ink-muted)]">
                                {statusLabel(r.result_status, r.state)}
                              </span>
                            </div>
                            <p className="mt-0.5 truncate text-xs text-[var(--ink-secondary)]">
                              {String(r.summary?.predicate || r.summary?.reason_code || r.state)}
                            </p>
                          </Link>
                        </li>
                      ))}
                    </ul>
                  )}
                </div>
              )}
            </div>
          ) : (
            <div className="space-y-5">
              {(settingsError || settingsNotice) && (
                <p
                  role={settingsError ? "alert" : "status"}
                  className={`rounded-lg border px-3 py-2 text-xs ${
                    settingsError
                      ? "border-[var(--disproved-border)] bg-[var(--disproved-bg)] text-[var(--disproved)]"
                      : "border-[var(--proved-border)] bg-[var(--proved-bg)] text-[var(--proved)]"
                  }`}
                >
                  {settingsError ?? settingsNotice}
                </p>
              )}

              {/* Account */}
              <div className="border-b border-[var(--line)] pb-4">
                <p className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                  Account
                </p>
                <div className="mt-2 flex items-center justify-between gap-2">
                  <div className="min-w-0">
                    <p className="truncate text-sm font-medium text-[var(--ink)]">
                      {email || "Signed in"}
                    </p>
                    {wsSettings && (
                      <p className="text-xs capitalize text-[var(--ink-muted)]">
                        {wsSettings.workspace.role}
                      </p>
                    )}
                  </div>
                  <button
                    type="button"
                    onClick={signOut}
                    className="btn-press shrink-0 rounded-full border border-[var(--line-strong)] bg-white/55 px-3 py-1 text-xs font-medium text-[var(--ink)] hover:bg-white/80"
                  >
                    Sign out
                  </button>
                </div>
              </div>

              {settingsState === "loading" && !wsSettings ? (
                <p className="py-6 text-center text-xs text-[var(--ink-muted)]">Loading settings…</p>
              ) : settingsState === "error" && !wsSettings ? (
                <div className="flex flex-col items-center gap-2 py-6 text-center text-xs">
                  <p className="text-[var(--disproved)]">Could not load workspace settings.</p>
                  <button
                    type="button"
                    onClick={() => void loadSettings()}
                    className="rounded-full border border-[var(--line-strong)] bg-white/60 px-3 py-1 text-[var(--ink)] hover:bg-white"
                  >
                    Retry
                  </button>
                </div>
              ) : (
                <>
                  {/* Workspace */}
                  <div className="space-y-2.5 border-b border-[var(--line)] pb-4">
                    <p className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                      Workspace
                    </p>

                    {workspaces.length > 1 && (
                      <select
                        aria-label="Switch workspace"
                        value={workspaceId ?? ""}
                        onChange={(e) => selectWorkspace(e.target.value)}
                        className="h-9 w-full rounded-lg border border-[var(--line-strong)] bg-white/65 px-2.5 text-xs font-medium text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none"
                      >
                        {workspaces.map((w) => (
                          <option key={w.id} value={w.id}>
                            {w.name} ({w.role})
                          </option>
                        ))}
                      </select>
                    )}

                    {wsSettings && canManage ? (
                      <form
                        onSubmit={(e) => {
                          e.preventDefault();
                          const next = wsNameDraft.trim();
                          if (next && next !== wsSettings.workspace.name) {
                            void patchSettings({ name: next }, "Workspace renamed");
                          }
                        }}
                        className="flex items-center gap-1.5"
                      >
                        <input
                          type="text"
                          aria-label="Workspace name"
                          value={wsNameDraft}
                          disabled={savingSettings}
                          maxLength={256}
                          onChange={(e) => setWsNameDraft(e.target.value)}
                          className="h-9 min-w-0 flex-1 rounded-lg border border-[var(--line)] bg-white/65 px-3 text-xs font-medium text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-60"
                        />
                        <button
                          type="submit"
                          disabled={
                            savingSettings ||
                            !wsNameDraft.trim() ||
                            wsNameDraft.trim() === wsSettings.workspace.name
                          }
                          className="h-9 shrink-0 rounded-lg bg-[var(--ink)] px-3 text-xs font-medium text-white transition-opacity disabled:opacity-35"
                        >
                          Save
                        </button>
                      </form>
                    ) : (
                      wsSettings && (
                        <p className="text-sm font-medium text-[var(--ink)]">
                          {wsSettings.workspace.name}
                        </p>
                      )
                    )}

                    {workspaceId && (
                      <div className="flex items-center justify-between gap-2 text-xs">
                        <span className="truncate font-mono text-[11px] text-[var(--ink-muted)]">
                          {workspaceId.slice(0, 8)}…{workspaceId.slice(-6)}
                        </span>
                        <button
                          type="button"
                          onClick={async () => {
                            try {
                              await navigator.clipboard.writeText(workspaceId);
                              setCopiedWsId(true);
                              setTimeout(() => setCopiedWsId(false), 1600);
                            } catch {
                              // Clipboard API may be blocked in restricted browser contexts.
                            }
                          }}
                          className="inline-flex shrink-0 items-center gap-1 text-[11px] font-medium text-[var(--ink-secondary)] hover:text-[var(--ink)]"
                        >
                          {copiedWsId ? (
                            <>
                              <Check className="h-3 w-3 text-[var(--proved)]" aria-hidden="true" />
                              Copied
                            </>
                          ) : (
                            <>
                              <Copy className="h-3 w-3" aria-hidden="true" />
                              Copy ID
                            </>
                          )}
                        </button>
                      </div>
                    )}
                  </div>

                  {/* Model */}
                  {wsSettings && (
                    <div className="space-y-2.5 border-b border-[var(--line)] pb-4">
                      <div className="flex items-center justify-between">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                          Model
                        </p>
                        <span className="inline-flex items-center gap-1.5 text-[11px] text-[var(--ink-secondary)]">
                          <span
                            className={`h-1.5 w-1.5 rounded-full ${
                              wsSettings.llm.configured ? "bg-[var(--proved)]" : "bg-[var(--disproved)]"
                            }`}
                          />
                          {wsSettings.llm.configured ? "API key set" : "API key missing"}
                        </span>
                      </div>

                      {canManage ? (
                        <select
                          aria-label="Active DeepSeek model"
                          disabled={savingSettings}
                          value={wsSettings.llm.model}
                          onChange={(e) =>
                            void patchSettings({ llm_model: e.target.value }, `Model: ${e.target.value}`)
                          }
                          className="h-9 w-full rounded-lg border border-[var(--line-strong)] bg-white/65 px-2.5 font-mono text-xs text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none disabled:opacity-60"
                        >
                          {wsSettings.llm.available_models.map((m) => (
                            <option key={m} value={m}>
                              {m}
                            </option>
                          ))}
                        </select>
                      ) : (
                        <p className="font-mono text-xs text-[var(--ink)]">
                          DeepSeek · {wsSettings.llm.model}
                        </p>
                      )}
                    </div>
                  )}

                  {/* Privacy Shield */}
                  {wsSettings?.shield && (
                    <div className="space-y-2.5 border-b border-[var(--line)] pb-4">
                      <div className="flex items-center justify-between">
                        <p className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                          Privacy Shield
                        </p>
                        <span className="font-mono text-[11px] text-[var(--ink-muted)]">
                          v{wsSettings.shield.policy_version}
                        </span>
                      </div>

                      {canManage ? (
                        <div className="space-y-2 text-xs">
                          <label className="flex cursor-pointer items-center justify-between gap-3">
                            <span className="text-[var(--ink)]">Outbound requests</span>
                            <input
                              type="checkbox"
                              disabled={savingSettings}
                              checked={wsSettings.shield.allow_external_inference}
                              onChange={(e) =>
                                void updateShieldPolicy({ allow_external_inference: e.target.checked })
                              }
                              className="h-4 w-4 accent-[var(--accent)]"
                            />
                          </label>
                          <label className="flex cursor-pointer items-center justify-between gap-3">
                            <span className="text-[var(--ink)]">Chat via DeepSeek</span>
                            <input
                              type="checkbox"
                              disabled={savingSettings}
                              checked={wsSettings.shield.allow_public_chat}
                              onChange={(e) =>
                                void updateShieldPolicy({ allow_public_chat: e.target.checked })
                              }
                              className="h-4 w-4 accent-[var(--accent)]"
                            />
                          </label>
                          <label className="flex cursor-pointer items-center justify-between gap-3">
                            <span className="text-[var(--ink)]">Math projections</span>
                            <input
                              type="checkbox"
                              disabled={savingSettings}
                              checked={Boolean(wsSettings.shield.allow_exact_math_coefficients)}
                              onChange={(e) =>
                                void updateShieldPolicy({ allow_exact_math_coefficients: e.target.checked })
                              }
                              className="h-4 w-4 accent-[var(--accent)]"
                            />
                          </label>
                          <label className="flex items-center justify-between gap-3 pt-0.5">
                            <span className="text-[var(--ink)]">Retention</span>
                            <select
                              aria-label="Retention days"
                              disabled={savingSettings}
                              value={wsSettings.shield.retention_days ?? 365}
                              onChange={(e) =>
                                void updateShieldPolicy({ retention_days: Number(e.target.value) })
                              }
                              className="h-7 rounded-md border border-[var(--line)] bg-white/65 px-2 font-mono text-[11px] text-[var(--ink)] focus:border-[var(--accent)] focus:outline-none"
                            >
                              {[30, 90, 365, 3650].map((days) => (
                                <option key={days} value={days}>
                                  {days} days
                                </option>
                              ))}
                            </select>
                          </label>
                        </div>
                      ) : (
                        <div className="space-y-1.5 text-xs">
                          <div className="flex justify-between">
                            <span className="text-[var(--ink-secondary)]">Outbound requests</span>
                            <span className="font-medium text-[var(--ink)]">
                              {wsSettings.shield.allow_external_inference ? "On" : "Off"}
                            </span>
                          </div>
                          <div className="flex justify-between">
                            <span className="text-[var(--ink-secondary)]">Chat via DeepSeek</span>
                            <span className="font-medium text-[var(--ink)]">
                              {wsSettings.shield.allow_public_chat ? "On" : "Off"}
                            </span>
                          </div>
                        </div>
                      )}
                    </div>
                  )}

                  {/* Usage */}
                  {wsSettings && (
                    <div className="border-b border-[var(--line)] pb-4">
                      <p className="text-[11px] font-medium uppercase tracking-wider text-[var(--ink-muted)]">
                        Usage
                      </p>
                      <div className="mt-2.5 grid grid-cols-2 gap-2">
                        {[
                          { label: "Chats", value: wsSettings.usage.conversations },
                          { label: "Runs", value: wsSettings.usage.runs },
                          { label: "Shield (24h)", value: wsSettings.usage.decisions_24h },
                          { label: "Redacted (24h)", value: wsSettings.usage.redactions_24h },
                        ].map((stat) => (
                          <div
                            key={stat.label}
                            className="rounded-xl border border-[var(--line)] bg-white/45 px-3 py-2"
                          >
                            <p className="tabular-nums text-base font-semibold leading-tight text-[var(--ink)]">
                              {stat.value}
                            </p>
                            <p className="text-[11px] text-[var(--ink-muted)]">{stat.label}</p>
                          </div>
                        ))}
                      </div>
                    </div>
                  )}
                </>
              )}

              {/* Compact links */}
              <div className="space-y-0.5">
                {[
                  { href: "/privacy", title: "Privacy & activity" },
                  { href: "/sources", title: "Data sources" },
                  { href: "/new", title: "Check an answer" },
                ].map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onClose}
                    className="group flex items-center justify-between rounded-lg px-2 py-2 text-xs font-medium text-[var(--ink)] transition-colors hover:bg-white/50"
                  >
                    <span className="group-hover:text-[var(--accent)]">{item.title}</span>
                    <ArrowUpRight className="h-3.5 w-3.5 text-[var(--ink-muted)]" aria-hidden="true" />
                  </Link>
                ))}
              </div>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
