"use client";

import { Clock, Settings } from "lucide-react";
import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";

export function TopNav({
  wide = false,
  onReset,
  onOpenHistory,
  onOpenSettings,
}: {
  wide?: boolean;
  onReset?: () => void;
  onOpenHistory?: () => void;
  onOpenSettings?: () => void;
}) {
  return (
    <header className="sticky top-0 z-30 border-b border-[var(--line)] bg-[var(--bg)]/90 backdrop-blur">
      <div className={`mx-auto flex items-center justify-between px-5 py-3.5 ${wide ? "w-full sm:px-8" : "max-w-5xl"}`}>
        <Link
          href="/"
          onClick={onReset}
          className="inline-flex items-center gap-2 text-[15px] font-semibold tracking-tight text-[var(--ink)]"
        >
          <BrandMark size={20} />
          <span>Axiara</span>
        </Link>

        <div className="flex items-center gap-2">
          {onOpenHistory && (
            <button
              type="button"
              onClick={onOpenHistory}
              className="btn-press inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 text-xs font-medium text-[var(--ink-secondary)] hover:border-[var(--line-strong)] hover:text-[var(--ink)]"
            >
              <Clock className="h-3.5 w-3.5" aria-hidden="true" />
              History
            </button>
          )}
          {onOpenSettings && (
            <button
              type="button"
              onClick={onOpenSettings}
              className="btn-press inline-flex h-8 items-center gap-1.5 rounded-full border border-[var(--line)] bg-[var(--surface)] px-3 text-xs font-medium text-[var(--ink-secondary)] hover:border-[var(--line-strong)] hover:text-[var(--ink)]"
            >
              <Settings className="h-3.5 w-3.5" aria-hidden="true" />
              Settings
            </button>
          )}
          {!onOpenHistory && !onOpenSettings && (
            <Link
              href="/ask"
              className="text-sm font-medium text-[var(--ink-secondary)] transition-colors hover:text-[var(--ink)]"
            >
              Ask
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}
