"use client";

import { ArrowRight } from "lucide-react";
import Link from "next/link";
import { useSession } from "@/lib/session";

import { BrandMark } from "@/components/BrandMark";

/**
 * Fixed Launch Page header that stays hidden during the full-screen IrisScroll opening
 * and gradient horizon, then glides smoothly over the unified warm cloud-ivory canvas.
 */
export function RevealHeader() {
  const { ready, token, signOut } = useSession();

  return (
    <header className="fixed inset-x-0 top-0 z-40 border-b border-[var(--line)]/60 bg-[var(--bg)]/90 text-[var(--ink)] backdrop-blur-md">
      <div className="mx-auto flex max-w-6xl items-center justify-between gap-4 px-5 py-3.5">
        <Link
          href="/"
          className="inline-flex items-center gap-2 text-[15px] font-medium tracking-tight"
        >
          <BrandMark size={18} />
          <span>Axiara</span>
        </Link>

        <nav
          className="hidden items-center gap-7 text-sm text-[var(--ink-muted)] md:flex"
          aria-label="Landing"
        >
          <a href="#overview" className="transition-colors hover:text-[var(--ink)]">
            Overview
          </a>
          <a href="#how-it-works" className="transition-colors hover:text-[var(--ink)]">
            How it works
          </a>
          <a href="#architecture" className="transition-colors hover:text-[var(--ink)]">
            Architecture
          </a>
        </nav>

        <div className="flex items-center gap-3">
          {ready && token ? (
            <>
              <Link href="/ask" className="text-sm font-medium hover:underline">Workspace</Link>
              <button type="button" onClick={signOut} className="text-sm font-medium hover:underline">Sign out</button>
            </>
          ) : (
            <Link href="/login" className="btn-press inline-flex items-center gap-1.5 rounded-full bg-[var(--ink)] px-4 py-2 text-xs font-medium text-white hover:bg-[var(--ink-hover)]">
              Sign in <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
            </Link>
          )}
        </div>
      </div>
    </header>
  );
}
