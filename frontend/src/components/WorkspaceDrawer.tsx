"use client";

import {
  ArrowUpRight,
  Clock,
  Lock,
  Plus,
  RefreshCw,
  Settings,
  X,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { BrandMark } from "@/components/BrandMark";
import { type RunSummary } from "@/lib/api";

export type DrawerTab = "history" | "settings";

interface WorkspaceDrawerProps {
  open: boolean;
  tab: DrawerTab;
  onTabChange: (tab: DrawerTab) => void;
  onClose: () => void;
  onNewCheck: () => void;
  runs: RunSummary[];
  onRefreshRuns?: () => void;
  privateMode: boolean;
  onTogglePrivate: () => void;
  workspaceId: string | null;
}

const FILTERS = [
  { id: "ALL", label: "All" },
  { id: "PROVED_SCOPED", label: "Verified" },
  { id: "DISPROVED", label: "Issue found" },
  { id: "TESTED_SNAPSHOT", label: "Data checked" },
  { id: "UNKNOWN", label: "Inconclusive" },
] as const;

function statusLabel(r: RunSummary): string {
  switch (r.result_status) {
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
    default:
      return r.state;
  }
}

/**
 * Floating frosted side drawer inside /ask housing both History and Settings
 * directly on the same workspace page — no separate /workspace or /settings pages needed.
 */
export function WorkspaceDrawer({
  open,
  tab,
  onTabChange,
  onClose,
  onNewCheck,
  runs,
  onRefreshRuns,
  privateMode,
  onTogglePrivate,
  workspaceId,
}: WorkspaceDrawerProps) {
  const [filter, setFilter] = useState<string>("ALL");

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") onClose();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, onClose]);

  const filteredRuns =
    filter === "ALL" ? runs : runs.filter((r) => r.result_status === filter);

  return (
    <>
      {/* Soft click-outside scrim */}
      <div
        aria-hidden={!open}
        onClick={onClose}
        className={`fixed inset-0 z-40 bg-[#200C0D]/26 backdrop-blur-[2px] transition-opacity duration-200 ${
          open ? "pointer-events-auto opacity-100" : "pointer-events-none opacity-0"
        }`}
      />

      {/* Floating glass side panel */}
      <aside
        role="dialog"
        aria-modal={open}
        aria-label={tab === "history" ? "Verification history" : "Workspace settings"}
        className={`fixed inset-y-3 left-3 z-50 flex w-[min(360px,calc(100vw-24px))] flex-col overflow-hidden rounded-2xl border border-[var(--line-strong)]/80 bg-[var(--bg)]/94 text-[var(--ink)] shadow-[0_24px_64px_rgba(24,9,9,0.28)] backdrop-blur-xl transition-transform duration-300 ease-[cubic-bezier(0.22,1,0.36,1)] ${
          open ? "translate-x-0" : "-translate-x-[calc(100%+24px)]"
        }`}
      >
        {/* Top bar */}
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
              className="btn-press inline-flex h-8 items-center gap-1 rounded-full border border-[var(--line-strong)] bg-[var(--surface)] px-2.5 text-xs font-medium text-[var(--ink)] hover:border-[var(--ink)]"
            >
              <Plus className="h-3.5 w-3.5" aria-hidden="true" />
              New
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

        {/* Floating tab switcher */}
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

        {/* Panel content */}
        <div className="flex-1 overflow-y-auto p-4">
          {tab === "history" ? (
            <div className="space-y-4">
              <div className="flex items-center justify-between gap-2">
                <span className="text-xs text-[var(--ink-muted)]">
                  {filteredRuns.length} {filteredRuns.length === 1 ? "run" : "runs"}
                </span>
                {onRefreshRuns && (
                  <button
                    type="button"
                    onClick={onRefreshRuns}
                    className="inline-flex items-center gap-1 text-xs text-[var(--ink-muted)] hover:text-[var(--ink)]"
                  >
                    <RefreshCw className="h-3 w-3" aria-hidden="true" />
                    Refresh
                  </button>
                )}
              </div>

              <div className="flex flex-wrap gap-1.5">
                {FILTERS.map((f) => (
                  <button
                    key={f.id}
                    type="button"
                    onClick={() => setFilter(f.id)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-medium transition-colors ${
                      filter === f.id
                        ? "bg-[var(--ink)] text-white"
                        : "bg-[var(--surface-subtle)] text-[var(--ink-secondary)] hover:text-[var(--ink)]"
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
                        href={`/runs/${r.id}`}
                        onClick={onClose}
                        className="group block py-3 transition-colors"
                      >
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-xs text-[var(--ink)] group-hover:text-[var(--accent)]">
                            {r.id.slice(0, 8)}
                          </span>
                          <span className="text-[11px] text-[var(--ink-muted)]">
                            {statusLabel(r)}
                          </span>
                        </div>
                        <p className="mt-0.5 truncate text-xs text-[var(--ink-secondary)]">
                          {String(r.summary?.reason_code || r.state)}
                        </p>
                      </Link>
                    </li>
                  ))}
                </ul>
              )}
            </div>
          ) : (
            <div className="space-y-6">
              {/* Privacy toggle */}
              <div className="space-y-2 border-b border-[var(--line)] pb-5">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <p className="text-sm font-medium text-[var(--ink)]">Private mode</p>
                    <p className="mt-0.5 text-xs text-[var(--ink-muted)]">
                      Keep all requests strictly local with zero outbound model calls.
                    </p>
                  </div>
                  <button
                    type="button"
                    role="switch"
                    aria-checked={privateMode}
                    onClick={onTogglePrivate}
                    className={`relative inline-flex h-6 w-11 shrink-0 items-center rounded-full transition-colors ${
                      privateMode ? "bg-[var(--accent)]" : "bg-[var(--line-strong)]"
                    }`}
                  >
                    <span
                      className={`inline-block h-4.5 w-4.5 rounded-full bg-white shadow transition-transform ${
                        privateMode ? "translate-x-5.5" : "translate-x-1"
                      }`}
                    />
                  </button>
                </div>
                <p className="inline-flex items-center gap-1.5 font-mono text-[11px] text-[var(--ink-secondary)]">
                  <Lock className="h-3 w-3" aria-hidden="true" />
                  {privateMode ? "local_only active" : "shield_gated active"}
                </p>
              </div>

              {/* Workspace ID */}
              {workspaceId && (
                <div className="border-b border-[var(--line)] pb-5">
                  <p className="text-xs text-[var(--ink-muted)]">Active workspace</p>
                  <p className="mt-1 truncate font-mono text-xs text-[var(--ink)]">{workspaceId}</p>
                </div>
              )}

              {/* Advanced controls */}
              <div className="space-y-1">
                <p className="mb-2 text-xs text-[var(--ink-muted)]">Advanced controls</p>
                {[
                  {
                    href: "/privacy",
                    title: "Shield & privacy policies",
                    desc: "Outbound allowlists, redaction, and audit records",
                  },
                  {
                    href: "/sources",
                    title: "Connected sources",
                    desc: "Manage pinned CSV snapshots and datasets",
                  },
                  {
                    href: "/new",
                    title: "Typed verification contracts",
                    desc: "Author explicit algebra or SQL contracts directly",
                  },
                ].map((item) => (
                  <Link
                    key={item.href}
                    href={item.href}
                    onClick={onClose}
                    className="group flex items-start justify-between gap-2 rounded-xl px-2.5 py-2.5 transition-colors hover:bg-[var(--surface-subtle)]"
                  >
                    <div>
                      <p className="text-sm font-medium text-[var(--ink)] group-hover:text-[var(--accent)]">
                        {item.title}
                      </p>
                      <p className="mt-0.5 text-xs text-[var(--ink-muted)]">{item.desc}</p>
                    </div>
                    <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--ink-muted)]" aria-hidden="true" />
                  </Link>
                ))}
                <a
                  href="http://127.0.0.1:8000/docs"
                  target="_blank"
                  rel="noreferrer"
                  className="group flex items-start justify-between gap-2 rounded-xl px-2.5 py-2.5 transition-colors hover:bg-[var(--surface-subtle)]"
                >
                  <div>
                    <p className="text-sm font-medium text-[var(--ink)] group-hover:text-[var(--accent)]">
                      API documentation
                    </p>
                    <p className="mt-0.5 text-xs text-[var(--ink-muted)]">OpenAPI reference on port 8000</p>
                  </div>
                  <ArrowUpRight className="mt-0.5 h-3.5 w-3.5 shrink-0 text-[var(--ink-muted)]" aria-hidden="true" />
                </a>
              </div>
            </div>
          )}
        </div>
      </aside>
    </>
  );
}
