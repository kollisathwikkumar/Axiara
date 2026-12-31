import type { Metadata } from "next";
import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";

export const metadata: Metadata = {
  title: "Privacy Policy",
  description: "How Axiara handles workspace data, authentication cookies, external AI egress, retention, and deletion.",
  alternates: { canonical: "/legal/privacy" },
  robots: { index: true, follow: true },
};

export default function LegalPrivacyPage() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <header className="border-b border-[var(--line)] bg-[var(--bg)]/90">
        <div className="mx-auto flex max-w-3xl items-center justify-between px-5 py-4">
          <Link href="/" className="inline-flex items-center gap-2 text-[15px] font-medium tracking-tight">
            <BrandMark size={18} />
            <span>Axiara</span>
          </Link>
          <nav className="flex items-center gap-5 text-xs text-[var(--ink-secondary)]">
            <Link href="/legal/terms" className="hover:text-[var(--ink)] hover:underline">
              Terms of Service
            </Link>
            <Link href="/ask" className="hover:text-[var(--ink)] hover:underline">
              Open workspace
            </Link>
          </nav>
        </div>
      </header>

      <main className="mx-auto max-w-3xl space-y-8 px-5 py-12 text-sm leading-relaxed text-[var(--ink-secondary)]">
        <div className="space-y-2 border-b border-[var(--line)] pb-6">
          <p className="font-mono text-xs uppercase tracking-wider text-[var(--accent)]">Legal &amp; Privacy</p>
          <h1 className="text-3xl font-semibold tracking-tight text-[var(--ink)]">Privacy Policy</h1>
          <p className="text-xs text-[var(--ink-muted)]">Last updated: December 31, 2026</p>
        </div>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">1. Data We Collect</h2>
          <ul className="list-disc space-y-1.5 pl-5">
            <li>
              <strong className="text-[var(--ink)]">Account &amp; authentication data:</strong> name, email address,
              email-verification status, hashed password (never stored in plaintext), and session timestamps.
            </li>
            <li>
              <strong className="text-[var(--ink)]">Workspace &amp; verification records:</strong> workspace names and
              memberships, prompts, attached CSV/JSON datasets, typed contracts, verification outcomes, immutable hashes,
              saved conversations, and exported reports.
            </li>
            <li>
              <strong className="text-[var(--ink)]">Operational &amp; security telemetry:</strong> redacted audit events
              (action, actor ID, resource ID, correlation ID), payload-free Privacy Shield decision codes, and IP-based
              rate-limit counters used strictly to prevent abuse.
            </li>
          </ul>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">2. Local-Only Default &amp; External AI (Axiara Shield)</h2>
          <p>
            Workspaces default to denying external AI inference. Formal algebra and SQL verification run inside isolated
            Axiara verification engines. When a workspace owner explicitly enables external inference or public chat in{" "}
            <strong className="text-[var(--ink)]">Security &amp; Privacy</strong>, outbound payloads are screened by
            Axiara Shield (positive allowlist projection and automated secret/PII/prompt-injection detectors). Pattern
            filtering is defense-in-depth and cannot guarantee arbitrary text contains no sensitive details—do not submit
            confidential, regulated, or secret data into external chat.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">3. Cookies &amp; Browser Storage</h2>
          <p>
            Axiara uses <strong className="text-[var(--ink)]">strictly necessary</strong> <code className="rounded bg-[var(--surface-subtle)] px-1 font-mono text-xs">HttpOnly</code>,{" "}
            <code className="rounded bg-[var(--surface-subtle)] px-1 font-mono text-xs">Secure</code> authentication
            session cookies to keep you signed in and protect against CSRF attacks. We do not use advertising cookies,
            third-party tracking pixels, or cross-site analytics cookies. Non-sensitive UI state (such as active
            workspace or conversation ID) is stored locally in your browser&apos;s session/local storage.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">4. Third-Party Service Providers</h2>
          <p>Depending on deployment configuration, Axiara relies on the following processors:</p>
          <ul className="list-disc space-y-1.5 pl-5">
            <li><strong className="text-[var(--ink)]">Cloudflare (Pages, Workers, D1):</strong> edge hosting, routing, TLS termination, and authentication session storage.</li>
            <li><strong className="text-[var(--ink)]">PostgreSQL hosting (e.g., Neon):</strong> tenant-isolated relational storage with Row-Level Security.</li>
            <li><strong className="text-[var(--ink)]">Backblaze B2:</strong> private content-addressed object storage for snapshots, evidence bundles, and exports.</li>
            <li><strong className="text-[var(--ink)]">DeepSeek API (opt-in only):</strong> external model inference when enabled by workspace policy.</li>
            <li><strong className="text-[var(--ink)]">Google OAuth (optional):</strong> third-party sign-in when configured and chosen by the user.</li>
            <li><strong className="text-[var(--ink)]">Better Auth Infrastructure:</strong> transactional verification and password-reset emails.</li>
            <li><strong className="text-[var(--ink)]">Sentry (error monitoring):</strong> configured with user info, cookies, headers, request bodies, query strings, AI prompts/outputs, and DB payloads disabled.</li>
          </ul>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">5. Retention &amp; Data Deletion</h2>
          <p>
            Workspaces configure a retention preference (1–3650 days) in Security &amp; Privacy. You can delete individual
            saved conversations directly from the History drawer at any time, and workspace owners can revoke member
            access immediately. Workspace owners can also delete a workspace via the authenticated workspace-deletion API
            endpoint (requiring recent reauthentication and slug confirmation). Automated scheduled deletion of expired
            historical artifacts is controlled by your deployment administrator.
          </p>
        </section>

        <section className="space-y-2.5">
          <h2 className="text-lg font-semibold text-[var(--ink)]">6. Your Rights &amp; Contact</h2>
          <p>
            Depending on your jurisdiction (such as GDPR or CCPA), you may have rights to access, export, correct, or
            delete your personal data. Before public commercial launch, the deployment operator should publish an active
            privacy/support inbox below and confirm applicable data-processing agreements (DPAs) with each enabled
            provider.
          </p>
          <p className="rounded-xl border border-[var(--line)] bg-[var(--surface)] px-4 py-3 text-xs text-[var(--ink-muted)]">
            Support &amp; privacy contact: configured by your deployment operator prior to public launch (update this
            page with your verified support email address before commercial release).
          </p>
        </section>
      </main>
    </div>
  );
}
