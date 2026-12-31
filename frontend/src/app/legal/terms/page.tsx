import type { Metadata } from "next";
import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";

export const metadata: Metadata = {
  title: "Terms of Service",
  description: "Terms governing use of Axiara, including verification scope limitations and acceptable use.",
  alternates: { canonical: "/legal/terms" },
  robots: { index: true, follow: true },
};

export default function LegalTermsPage() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <header className="border-b border-[var(--line)] bg-[var(--bg)]/90">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-5 py-4">
          <Link href="/" className="inline-flex items-center gap-2 text-[15px] font-medium tracking-tight">
            <BrandMark size={18} />
            <span>Axiara</span>
          </Link>
          <nav className="flex items-center gap-5 text-xs text-[var(--ink-secondary)]">
            <Link href="/legal/privacy" className="hover:text-[var(--ink)] hover:underline">
              Privacy Policy
            </Link>
            <Link href="/ask" className="hover:text-[var(--ink)] hover:underline">
              Open workspace
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-3xl space-y-8 px-5 py-12 text-sm leading-relaxed text-[var(--ink-secondary)]">
        <div className="space-y-2 border-b border-[var(--line)] pb-6">
          <p className="font-mono text-xs uppercase tracking-wider text-[var(--accent)]">Legal</p>
          <h1 className="text-3xl font-semibold tracking-tight text-[var(--ink)]">Terms of Service</h1>
          <p className="text-xs text-[var(--ink-muted)]">Last updated: December 31, 2026</p>
        </div>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">1. Service Description &amp; Verification Scope</h2>
          <p>
            Axiara provides verification tooling for restricted univariate real algebra and read-only SQL queries over
            pinned dataset snapshots. Verification results strictly reflect the stated assumptions, domain guards, and
            snapshot bytes recorded with each run:
          </p>
          <ul className="list-disc space-y-1.5 pl-5">
            <li><code className="font-mono text-xs">PROVED_SCOPED</code> applies only within the explicitly encoded real-number scope.</li>
            <li><code className="font-mono text-xs">TESTED_SNAPSHOT</code> confirms agreement against a reference evaluator on a finite snapshot—not universal SQL equivalence.</li>
            <li><code className="font-mono text-xs">UNKNOWN</code> indicates Axiara abstained; execution completion never implies correctness.</li>
            <li>Cryptographic manifest signatures confirm byte consistency and signer identity, not authenticity of external real-world measurements.</li>
          </ul>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">2. Acceptable Use</h2>
          <p>
            You agree not to attempt to bypass authentication, Row-Level Security, sandbox isolation, rate limits, or
            Axiara Shield policies; submit unlawful content; or upload data you are not authorized to process.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">3. Account Responsibilities</h2>
          <p>
            You are responsible for maintaining the confidentiality of your login credentials and for activity performed
            within workspaces where you hold membership. Report suspected unauthorized access to your workspace owner or
            deployment administrator promptly.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">4. Disclaimer &amp; Limitation of Liability</h2>
          <p>
            Axiara is provided &ldquo;as is&rdquo; without warranties of merchantability, fitness for a particular
            purpose, or uninterrupted availability. Do not rely on Axiara as the sole safeguard for safety-critical,
            medical, legal, or financial decisions without independent human review.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">5. Contact</h2>
          <p className="rounded-xl border border-[var(--line)] bg-[var(--surface)] px-4 py-3 text-xs text-[var(--ink-muted)]">
            Legal &amp; support inquiries: configured by your deployment operator prior to public launch. These starter
            terms should be reviewed by qualified legal counsel before commercial operation.
          </p>
        </section>
      </main>
    </div>
  );
}
