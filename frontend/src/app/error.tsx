"use client";

import Link from "next/link";
import { useEffect } from "react";

import { BrandMark } from "@/components/BrandMark";

export default function RouteError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  useEffect(() => {
    // Log only sanitized error digest without user payloads.
    if (error.digest) {
      console.error("Route error digest:", error.digest);
    }
  }, [error.digest]);

  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-[var(--bg)] px-5 py-16 text-center text-[var(--ink)]">
      <div className="w-full max-w-md space-y-5 rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-8 shadow-sm">
        <div className="flex justify-center">
          <BrandMark size={30} />
        </div>
        <p className="font-mono text-xs font-medium uppercase tracking-widest text-[var(--disproved)]">
          Unexpected error
        </p>
        <h1 className="heading-balance text-2xl font-semibold tracking-tight">
          Something went wrong.
        </h1>
        <p className="body-pretty text-sm leading-relaxed text-[var(--ink-secondary)]">
          An unexpected error interrupted this view. No verification verdict was changed. Try again or return home.
        </p>
        {error.digest && (
          <p className="font-mono text-[11px] text-[var(--ink-muted)]">
            Reference: {error.digest}
          </p>
        )}
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <button
            type="button"
            onClick={reset}
            className="btn-press inline-flex h-10 items-center rounded-full bg-[var(--ink)] px-5 text-sm font-medium text-white hover:bg-[var(--ink-hover)]"
          >
            Try again
          </button>
          <Link
            href="/"
            className="btn-press inline-flex h-10 items-center rounded-full border border-[var(--line-strong)] px-5 text-sm font-medium text-[var(--ink)] hover:bg-[var(--bg)]"
          >
            Go home
          </Link>
        </div>
      </div>
    </main>
  );
}
