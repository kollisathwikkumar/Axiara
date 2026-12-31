import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";

export default function NotFound() {
  return (
    <main className="flex min-h-screen flex-col items-center justify-center bg-[var(--bg)] px-5 py-16 text-center text-[var(--ink)]">
      <div className="w-full max-w-md space-y-5 rounded-3xl border border-[var(--line)] bg-[var(--surface)] p-8 shadow-sm">
        <div className="flex justify-center">
          <BrandMark size={30} />
        </div>
        <p className="font-mono text-xs font-medium uppercase tracking-widest text-[var(--accent)]">
          404 · Page not found
        </p>
        <h1 className="heading-balance text-2xl font-semibold tracking-tight">
          We couldn&apos;t find that page.
        </h1>
        <p className="body-pretty text-sm leading-relaxed text-[var(--ink-secondary)]">
          The link may be outdated or moved. Return to Axiara home or open your verification workspace.
        </p>
        <div className="flex flex-wrap items-center justify-center gap-3 pt-2">
          <Link
            href="/"
            className="btn-press inline-flex h-10 items-center rounded-full border border-[var(--line-strong)] px-5 text-sm font-medium text-[var(--ink)] hover:bg-[var(--bg)]"
          >
            Go home
          </Link>
          <Link
            href="/ask"
            className="btn-press inline-flex h-10 items-center rounded-full bg-[var(--ink)] px-5 text-sm font-medium text-white hover:bg-[var(--ink-hover)]"
          >
            Open workspace
          </Link>
        </div>
      </div>
    </main>
  );
}
