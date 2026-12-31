import type { Metadata } from "next";
import { ArrowRight } from "lucide-react";
import Link from "next/link";

import { BrandMark } from "@/components/BrandMark";
import { HowItWorksParticle } from "@/components/HowItWorksParticle";
import { RevealHeader } from "@/components/RevealHeader";
import { CoolBlobEffect } from "@/components/ui/cool-blob-effect";
import { IrisScroll } from "@/components/ui/iris-scroll";
import { ScrollGradientReveal } from "@/components/ui/scroll-gradient-reveal";
import { ScrollReveal } from "@/components/ui/scroll-reveal";

const CAPABILITIES = [
  {
    title: "Real algebra",
    body: "Univariate polynomial and rational equations or inequalities checked with explicit real-domain guards under Kleene three-valued logic, Z3, SymPy, and independent exact rational witnesses.",
  },
  {
    title: "Read-only SQL",
    body: "Queries pass a strict SQLGlot class allowlist into an isolated DuckDB subprocess and are cross-checked against a pure-Python oracle over pinned dataset snapshots.",
  },
  {
    title: "AI-assisted answers",
    body: "General questions use DeepSeek when permitted by workspace policy. Supported algebra checks use the local verifier. Avoid sharing sensitive information.",
  },
];

const COMPONENTS = [
  {
    name: "Axiara Reason",
    role: "Proposal gateway",
    desc: "DeepSeek-compatible interpretation layer behind POST /v1/ask. Handles plain-English parsing, streaming caps, and private local-only fallback when no API key is configured.",
    limit: "Never marks a claim verified.",
  },
  {
    name: "Axiara Verify",
    role: "Deterministic checkers",
    desc: "Two bounded verification adapters: univariate real algebra (restricted AST, Kleene 3-valued Z3, SymPy summary, exact Fraction witness re-check) and read-only SQL analytics (SQLGlot allowlist, DuckDB, pure-Python oracle).",
    limit: "Stripped, timeout-bounded subprocesses.",
  },
  {
    name: "Axiara Trace",
    role: "Evidence & lineage",
    desc: "Immutable snapshots, HKDF-signed evidence manifests, downstream invalidation DAG, durable outbox ordering, PostgreSQL 17 Row-Level Security, and formula-safe JSON/Markdown/CSV exports.",
    limit: "Signatures verify byte integrity, not external truth.",
  },
  {
    name: "Axiara Shield",
    role: "Privacy boundary",
    desc: "Default-deny outbound policy with NFKC/zero-width normalization, secret/PII/internal-URL/prompt-injection detectors, AST-validated math projections, aliased schemas, and signed gateway clearance tokens.",
    limit: "External chat is subject to workspace policy and input screening.",
  },
];

const STATUS_ITEMS = [
  {
    label: "Verified",
    code: "PROVED_SCOPED",
    meaning: "A supported formal claim holds under recorded assumptions using an accepted checker.",
  },
  {
    label: "Data checked",
    code: "TESTED_SNAPSHOT",
    meaning: "Query output matched an independent reference evaluator on a pinned snapshot — never overclaimed as universal SQL equivalence.",
  },
  {
    label: "Issue found",
    code: "DISPROVED",
    meaning: "A reproducible counterexample witness violates the proposed answer within its stated scope.",
  },
  {
    label: "Inconclusive",
    code: "UNKNOWN",
    meaning: "Timeout, unsupported syntax, or ambiguous request. Axiara abstains instead of guessing.",
  },
  {
    label: "Rejected",
    code: "REJECTED",
    meaning: "Blocked by Shield privacy policy, read-only SQL allowlist, or input contract validation before execution.",
  },
];

const IRIS_IMAGE = {
  src: "/axiara-hero.jpg",
  alt: "Painterly cloud sky and sunlit terracotta meadow over deep crimson grass with the Axiara wordmark",
};

const SITE_URL = process.env.NEXT_PUBLIC_SITE_URL || "https://axiara-workspace.pages.dev";

export const metadata: Metadata = {
  alternates: { canonical: "/" },
  robots: { index: true, follow: true },
};

const JSON_LD = {
  "@context": "https://schema.org",
  "@type": "SoftwareApplication",
  name: "Axiara",
  applicationCategory: "EducationalApplication",
  operatingSystem: "Web",
  url: SITE_URL,
  description:
    "Independent formal verification for real algebra and read-only SQL over pinned dataset snapshots.",
};

export default function LaunchPage() {
  return (
    <div className="min-h-screen bg-[var(--bg)] text-[var(--ink)]">
      <script
        type="application/ld+json"
        dangerouslySetInnerHTML={{ __html: JSON.stringify(JSON_LD) }}
      />
      {/* Hidden during full-screen opening and gradient bridge; adapts seamlessly to light/dark sections */}
      <RevealHeader />

      {/* Full-screen scroll-opening Iris hero */}
      <IrisScroll
        text="Every verified claim starts as one small check."
        at={4}
        image={IRIS_IMAGE}
        length={1.35}
        ground="#281110"
        ink="#F8EDED"
        circleInk="#B03E47"
        weight={500}
      >
        <div className="flex h-full flex-col justify-end bg-[linear-gradient(0deg,#200C0D_0%,rgba(32,12,13,0.72)_10%,rgba(40,17,16,0.34)_26%,transparent_46%)] px-[5vw] pb-[5.5vh] text-[#F8EDED]">
          <div className="flex flex-col justify-between gap-4 sm:flex-row sm:items-end">
            <div>
              <h1 className="text-[clamp(1.85rem,3.6vw,3.1rem)] font-medium leading-[1.02] tracking-[-0.035em]">
                Proof, Brought Into Focus.
              </h1>
              <p className="mt-2 max-w-[30rem] text-[15px] leading-[22px] text-[#F8EDED]/80">
                Independent verification for real algebra and read-only SQL. Models propose; isolated engines decide.
              </p>
            </div>
            <div className="flex shrink-0 flex-wrap items-center gap-6 pb-0.5">
              <Link
                href="/ask"
                className="group inline-flex items-center gap-2 text-[15px] font-medium text-[#F8EDED] underline decoration-[#F8EDED]/45 underline-offset-4 transition-colors hover:decoration-[#F8EDED]"
              >
                Open Axiara
                <ArrowRight
                  className="h-4 w-4 transition-transform duration-200 group-hover:translate-x-0.5"
                  aria-hidden="true"
                />
              </Link>
              <a
                href="#overview"
                className="text-[15px] text-[#F8EDED]/70 transition-colors hover:text-[#F8EDED]"
              >
                Scroll to explore
              </a>
            </div>
          </div>
        </div>
      </IrisScroll>

      {/* Compact scroll-driven WebGL rising-hill horizon bridge */}
      <ScrollGradientReveal
        stageHeightVh={22}
        beforeColor="#200C0D"
        gradient={["#4A1D1D", "#8B3236", "#C24F58", "#E2A187", "#F2DDD7"]}
        afterColor="#F7F3F2"
        waveHeight={0.48}
        waveWidth={0.5}
        wavePosition={0.5}
        softness={0.34}
        grain={4}
        smoothness={0.14}
        beforeText=""
        beforeText2=""
        afterText=""
        afterText2=""
        label="Axiara gradient horizon transition from hero to overview"
      />

      {/* Unified warm cloud-ivory canvas with drifting CoolBlobEffect behind every content section */}
      <div className="relative z-10 overflow-hidden bg-[var(--bg)]">
        <CoolBlobEffect />

        {/* Editorial overview — tight spacing, pure typography, zero demo boxes or badges */}
        <section id="overview" className="relative z-10 scroll-mt-14 bg-transparent">
          <div className="mx-auto grid max-w-6xl items-start gap-12 px-5 pt-12 pb-14 lg:grid-cols-12 lg:gap-16 lg:pt-14 lg:pb-16">
            <ScrollReveal className="min-w-0 lg:col-span-6">
              <h2 className="heading-balance text-3xl font-medium leading-[1.08] tracking-[-0.03em] sm:text-4xl">
                Built to verify, not just sound right.
              </h2>
              <p className="body-pretty mt-4 max-w-lg text-[15px] leading-relaxed text-[var(--ink-secondary)]">
                Language models are confident even when they drop a denominator guard, invent a root, or misread a
                dataset snapshot. Axiara replaces confidence with isolated deterministic engines and pinned evidence.
              </p>
              <p className="body-pretty mt-3 max-w-lg text-[15px] leading-relaxed text-[var(--ink-secondary)]">
                Submit a question in plain English inside Ask, or attach a CSV directly. Privacy policies, domain
                assumptions, and solver checks happen quietly underneath.
              </p>
              <div className="mt-7 flex flex-wrap items-center gap-6">
                <Link
                  href="/ask"
                  className="btn-press inline-flex h-10 items-center gap-2 rounded-full bg-[var(--ink)] px-5 text-sm font-medium text-white hover:bg-[var(--ink-hover)]"
                >
                  Open workspace
                  <ArrowRight className="h-3.5 w-3.5" aria-hidden="true" />
                </Link>
                <Link href="/privacy" className="text-sm text-[var(--ink-secondary)] underline decoration-[var(--line-strong)] underline-offset-4 hover:text-[var(--ink)]">
                  Explore privacy
                </Link>
              </div>
            </ScrollReveal>

            <ScrollReveal delay={100} className="min-w-0 lg:col-span-6">
              <dl className="divide-y divide-[var(--line)]/80 border-t border-b border-[var(--line)]/80">
                {CAPABILITIES.map((item) => (
                  <div key={item.title} className="grid gap-2 py-5 sm:grid-cols-12 sm:items-baseline sm:gap-5">
                    <dt className="text-sm font-medium tracking-tight text-[var(--ink)] sm:col-span-4">
                      {item.title}
                    </dt>
                    <dd className="body-pretty text-sm leading-relaxed text-[var(--ink-secondary)] sm:col-span-8">
                      {item.body}
                    </dd>
                  </div>
                ))}
              </dl>
            </ScrollReveal>
          </div>
        </section>

        {/* How it works — unified cream canvas constellation with cursor-reactive Axiara particle wordmark */}
        <HowItWorksParticle />

        {/* Architecture — open hairline ledger with exact backend boundaries */}
        <section id="architecture" className="relative z-10 scroll-mt-14 border-b border-[var(--line)]/80 bg-transparent">
          <div className="mx-auto max-w-6xl px-5 py-16 lg:py-20">
            <ScrollReveal className="max-w-2xl">
              <h2 className="heading-balance text-2xl font-medium tracking-[-0.025em] sm:text-3xl">
                Four separated trust boundaries.
              </h2>
              <p className="body-pretty mt-3 text-[15px] leading-relaxed text-[var(--ink-secondary)]">
                Multi-tenant PostgreSQL 17 with Row-Level Security keeps every workspace isolated while subprocess
                sandboxes prevent untrusted expressions or queries from touching the API host.
              </p>
            </ScrollReveal>

            <div className="mt-10 divide-y divide-[var(--line)]/80 border-t border-b border-[var(--line)]/80">
              {COMPONENTS.map((c, i) => (
                <ScrollReveal
                  key={c.name}
                  delay={i * 70}
                  className="grid gap-3 py-6 sm:grid-cols-12 sm:items-baseline sm:gap-6"
                >
                  <div className="sm:col-span-3">
                    <h3 className="text-base font-medium tracking-tight text-[var(--ink)]">{c.name}</h3>
                    <p className="mt-0.5 text-xs text-[var(--ink-muted)]">{c.role}</p>
                  </div>
                  <p className="body-pretty text-sm leading-relaxed text-[var(--ink-secondary)] sm:col-span-6">
                    {c.desc}
                  </p>
                  <p className="text-xs font-medium text-[var(--ink)] sm:col-span-3 sm:text-right">{c.limit}</p>
                </ScrollReveal>
              ))}
            </div>
          </div>
        </section>

        {/* Honest verdicts & scope — pure typographic ledger */}
        <section className="relative z-10 border-b border-[var(--line)]/80 bg-transparent">
          <div className="mx-auto max-w-6xl px-5 py-16 lg:py-20">
            <ScrollReveal className="max-w-2xl">
              <h2 className="heading-balance text-2xl font-medium tracking-[-0.025em] sm:text-3xl">
                Finishing a run never implies correctness.
              </h2>
              <p className="body-pretty mt-3 text-[15px] leading-relaxed text-[var(--ink-secondary)]">
                Axiara does not claim universal verification of arbitrary prose or unbounded SQL equivalence. It covers
                univariate real polynomial and rational equations/inequalities and read-only SQL over pinned snapshots,
                and explicitly abstains when scope is exceeded.
              </p>
            </ScrollReveal>

            <dl className="mt-8 divide-y divide-[var(--line)]/80 border-t border-b border-[var(--line)]/80">
              {STATUS_ITEMS.map(({ label, code, meaning }, i) => (
                <ScrollReveal
                  key={code}
                  delay={i * 55}
                  className="grid gap-2 py-4 sm:grid-cols-12 sm:items-baseline sm:gap-6"
                >
                  <dt className="text-sm font-medium text-[var(--ink)] sm:col-span-3">{label}</dt>
                  <dd className="font-mono text-xs text-[var(--ink-muted)] sm:col-span-3">{code}</dd>
                  <dd className="text-sm text-[var(--ink-secondary)] sm:col-span-6">{meaning}</dd>
                </ScrollReveal>
              ))}
            </dl>
          </div>
        </section>

        {/* Workspace index & bottom CTA */}
        <section className="relative z-10 border-b border-[var(--line)]/80 bg-transparent">
          <ScrollReveal className="mx-auto flex max-w-6xl flex-col items-start justify-between gap-8 px-5 py-14 lg:flex-row lg:items-end">
            <div className="space-y-4">
              <h2 className="text-2xl font-medium tracking-[-0.025em]">Where to go next</h2>
              <nav
                className="flex flex-wrap gap-x-7 gap-y-2.5 text-sm text-[var(--ink-secondary)]"
                aria-label="Workspace sections"
              >
                <Link
                  href="/ask"
                  className="underline decoration-[var(--line-strong)] underline-offset-4 hover:text-[var(--ink)] hover:decoration-[var(--ink)]"
                >
                  Ask workspace
                </Link>
                <Link
                  href="/privacy"
                  className="underline decoration-[var(--line-strong)] underline-offset-4 hover:text-[var(--ink)] hover:decoration-[var(--ink)]"
                >
                  Shield &amp; privacy
                </Link>
                <Link
                  href="/sources"
                  className="underline decoration-[var(--line-strong)] underline-offset-4 hover:text-[var(--ink)] hover:decoration-[var(--ink)]"
                >
                  Connected sources
                </Link>
                <Link
                  href="/new"
                  className="underline decoration-[var(--line-strong)] underline-offset-4 hover:text-[var(--ink)] hover:decoration-[var(--ink)]"
                >
                  Advanced contracts
                </Link>
              </nav>
            </div>

            <Link
              href="/ask"
              className="btn-press inline-flex h-11 shrink-0 items-center gap-2 rounded-full bg-[var(--ink)] px-6 text-sm font-medium text-white hover:bg-[var(--ink-hover)]"
            >
              Open Axiara
              <ArrowRight className="h-4 w-4" aria-hidden="true" />
            </Link>
          </ScrollReveal>
        </section>

        {/* Minimal footer */}
        <footer className="relative z-10 bg-transparent">
          <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-5 py-7 text-xs text-[var(--ink-muted)]">
            <div className="inline-flex items-center gap-2 font-medium text-[var(--ink)]">
              <BrandMark size={16} />
              <span>Axiara</span>
            </div>
            <div className="flex flex-wrap items-center gap-5">
              <Link href="/ask" className="hover:text-[var(--ink)]">
                Ask
              </Link>
              <Link href="/privacy" className="hover:text-[var(--ink)]">
                Shield
              </Link>
              <Link href="/legal/privacy" className="hover:text-[var(--ink)]">
                Privacy Policy
              </Link>
              <Link href="/legal/terms" className="hover:text-[var(--ink)]">
                Terms
              </Link>
              <Link href="/" className="hover:text-[var(--ink)]">Home</Link>
            </div>
          </div>
        </footer>
      </div>
    </div>
  );
}
