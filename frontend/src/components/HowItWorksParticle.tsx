"use client";

import { useEffect, useRef, useState } from "react";

import { ParticleWordmark } from "@/components/ui/particle-wordmark";

interface Stage {
  num: string;
  title: string;
  body: string;
  detail: string;
  align: "left" | "center" | "right";
}

const TOP_STAGES: Stage[] = [
  {
    num: "01",
    title: "Interpret & bind",
    body: "Plain-English questions, pasted answers, and CSV files map into typed contracts without solver syntax.",
    detail: "POST /v1/ask",
    align: "left",
  },
  {
    num: "02",
    title: "Preserve domain guards",
    body: "Denominators and real-number domains stay explicit under Kleene three-valued logic before canceling terms.",
    detail: "Restricted AST · x ≠ a",
    align: "center",
  },
  {
    num: "03",
    title: "Enforce privacy policy",
    body: "Shield applies default-deny egress, NFKC secret/PII/injection checks, and allowlisted projections.",
    detail: "Local-only default",
    align: "right",
  },
];

const BOTTOM_STAGES: Stage[] = [
  {
    num: "04",
    title: "Run isolated checkers",
    body: "Algebra runs in stripped Z3/SymPy subprocesses; SQL uses a SQLGlot allowlist, DuckDB, and a Python oracle.",
    detail: "Z3 · SymPy · DuckDB",
    align: "left",
  },
  {
    num: "05",
    title: "Validate witnesses & lineage",
    body: "Counterexamples are re-checked with exact Fractions; upstream changes invalidate dependent runs.",
    detail: "Lineage DAG",
    align: "center",
  },
  {
    num: "06",
    title: "Sign & record evidence",
    body: "Pinned snapshots, HKDF manifests, PostgreSQL 17 RLS, SSE replay, and formula-safe exports.",
    detail: "HKDF · RLS",
    align: "right",
  },
];

const ALL_STAGES = [...TOP_STAGES, ...BOTTOM_STAGES];

const TOP_CURVES = [
  { d: "M 412 66 C 322 30, 210 34, 108 6", sx: 412, sy: 66, ex: 108, ey: 6, delay: 80 },
  { d: "M 576 64 C 570 40, 582 26, 576 6", sx: 576, sy: 64, ex: 576, ey: 6, delay: 200 },
  { d: "M 740 66 C 830 30, 942 34, 1044 6", sx: 740, sy: 66, ex: 1044, ey: 6, delay: 320 },
];

const BOTTOM_CURVES = [
  { d: "M 412 6 C 322 42, 210 38, 108 66", sx: 412, sy: 6, ex: 108, ey: 66, delay: 440 },
  { d: "M 576 8 C 570 32, 582 46, 576 66", sx: 576, sy: 8, ex: 576, ey: 66, delay: 560 },
  { d: "M 740 6 C 830 42, 942 38, 1044 66", sx: 740, sy: 6, ex: 1044, ey: 66, delay: 680 },
];

function StageNote({
  stage,
  visible,
  delay,
  direction,
}: {
  stage: Stage;
  visible: boolean;
  delay: number;
  direction: "up" | "down";
}) {
  const alignClass =
    stage.align === "center"
      ? "text-center items-center"
      : stage.align === "right"
        ? "text-right items-end"
        : "text-left items-start";

  const hiddenShift = direction === "up" ? "translate-y-4" : "-translate-y-4";

  return (
    <div
      style={{ transitionDelay: `${delay}ms` }}
      className={`flex flex-col ${alignClass} transition-[opacity,transform] duration-700 ease-[cubic-bezier(0.22,1,0.36,1)] ${
        visible ? "translate-y-0 opacity-100" : `${hiddenShift} opacity-0`
      }`}
    >
      <span className="tabular-nums font-mono text-[11px] font-medium text-[#9A2832]">{stage.num}</span>
      <h3 className="mt-1 text-[15px] font-semibold tracking-tight text-[#1A0909]">{stage.title}</h3>
      <p className="body-pretty mt-1.5 max-w-[30ch] text-[13px] leading-relaxed text-[#2E1616]">
        {stage.body}
      </p>
      <span className="mt-2 font-mono text-[11px] font-medium text-[#4B292A]">{stage.detail}</span>
    </div>
  );
}

/**
 * Interactive "How Axiara works" constellation on the unified warm cloud-ivory
 * canvas. Curved hairline pointers draw outward from the cursor-reactive
 * particle wordmark on scroll, revealing all six stages together with zero boxes.
 */
export function HowItWorksParticle() {
  const sectionRef = useRef<HTMLElement>(null);
  const [revealed, setRevealed] = useState(false);

  useEffect(() => {
    const el = sectionRef.current;
    if (!el) return;
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) {
      setRevealed(true);
      return;
    }
    const io = new IntersectionObserver(
      ([entry]) => {
        if (entry.isIntersecting) {
          setRevealed(true);
          io.disconnect();
        }
      },
      { threshold: 0.16 },
    );
    io.observe(el);
    return () => io.disconnect();
  }, []);

  return (
    <section
      id="how-it-works"
      ref={sectionRef}
      aria-label="How Axiara works"
      className="relative w-full scroll-mt-14 border-t border-b border-[var(--line)]/80 bg-transparent text-[var(--ink)]"
    >
      <div className="relative z-10 mx-auto max-w-6xl px-5 py-10 sm:px-8 lg:py-12">
        {/* Minimal heading */}
        <div className="mb-6 text-center lg:mb-7">
          <h2 className="text-2xl font-semibold tracking-[-0.025em] text-[#1A0909] sm:text-3xl">
            How Axiara works
          </h2>
          <p className="mx-auto mt-1.5 max-w-lg text-sm font-medium text-[#3D2020]">
            Move across the wordmark to scatter the field. All six stages connect directly to its pipeline.
          </p>
        </div>

        {/* Desktop constellation layout: 3 box-free notes above, curved pointers, Axiara particle wordmark, curved pointers, 3 box-free notes below */}
        <div className="hidden lg:block">
          <div className="grid grid-cols-3 gap-x-10">
            {TOP_STAGES.map((stage, i) => (
              <StageNote
                key={stage.num}
                stage={stage}
                visible={revealed}
                delay={140 + i * 110}
                direction="up"
              />
            ))}
          </div>

          <svg
            viewBox="0 0 1152 72"
            className="pointer-events-none block h-[68px] w-full overflow-visible"
            aria-hidden="true"
          >
            {TOP_CURVES.map((c, i) => (
              <g key={i}>
                <path
                  d={c.d}
                  fill="none"
                  pathLength={1}
                  stroke={revealed ? "rgba(138,34,43,0.68)" : "rgba(138,34,43,0)"}
                  strokeWidth="1.4"
                  strokeLinecap="round"
                  style={{
                    strokeDasharray: 1,
                    strokeDashoffset: revealed ? 0 : 1,
                    transition: `stroke-dashoffset 900ms cubic-bezier(0.22,1,0.36,1) ${c.delay}ms, stroke 600ms ease ${c.delay}ms`,
                  }}
                />
                <circle
                  cx={c.sx}
                  cy={c.sy}
                  r={3.0}
                  fill="#9A2832"
                  style={{
                    opacity: revealed ? 0.96 : 0,
                    transition: `opacity 450ms ease ${c.delay}ms`,
                  }}
                />
                <circle
                  cx={c.ex}
                  cy={c.ey}
                  r={2.4}
                  fill="#1A0909"
                  style={{
                    opacity: revealed ? 0.85 : 0,
                    transition: `opacity 450ms ease ${c.delay + 520}ms`,
                  }}
                />
              </g>
            ))}
          </svg>

          <div className="mx-auto w-full max-w-4xl">
            <ParticleWordmark text="Axiara" theme="light" className="h-[158px]" />
          </div>

          <svg
            viewBox="0 0 1152 72"
            className="pointer-events-none block h-[68px] w-full overflow-visible"
            aria-hidden="true"
          >
            {BOTTOM_CURVES.map((c, i) => (
              <g key={i}>
                <path
                  d={c.d}
                  fill="none"
                  pathLength={1}
                  stroke={revealed ? "rgba(138,34,43,0.68)" : "rgba(138,34,43,0)"}
                  strokeWidth="1.4"
                  strokeLinecap="round"
                  style={{
                    strokeDasharray: 1,
                    strokeDashoffset: revealed ? 0 : 1,
                    transition: `stroke-dashoffset 900ms cubic-bezier(0.22,1,0.36,1) ${c.delay}ms, stroke 600ms ease ${c.delay}ms`,
                  }}
                />
                <circle
                  cx={c.sx}
                  cy={c.sy}
                  r={3.0}
                  fill="#9A2832"
                  style={{
                    opacity: revealed ? 0.96 : 0,
                    transition: `opacity 450ms ease ${c.delay}ms`,
                  }}
                />
                <circle
                  cx={c.ex}
                  cy={c.ey}
                  r={2.4}
                  fill="#1A0909"
                  style={{
                    opacity: revealed ? 0.85 : 0,
                    transition: `opacity 450ms ease ${c.delay + 520}ms`,
                  }}
                />
              </g>
            ))}
          </svg>

          <div className="grid grid-cols-3 gap-x-10">
            {BOTTOM_STAGES.map((stage, i) => (
              <StageNote
                key={stage.num}
                stage={stage}
                visible={revealed}
                delay={500 + i * 110}
                direction="down"
              />
            ))}
          </div>
        </div>

        {/* Mobile & tablet fallback */}
        <div className="lg:hidden">
          <div className="mx-auto mb-8 w-full max-w-2xl">
            <ParticleWordmark text="Axiara" theme="light" className="h-[160px] sm:h-[200px]" />
          </div>

          <ol className="mx-auto max-w-xl space-y-6 border-l border-[var(--accent)]/35 pl-6">
            {ALL_STAGES.map((stage, i) => (
              <li
                key={stage.num}
                style={{ transitionDelay: `${i * 80}ms` }}
                className={`relative transition-[opacity,transform] duration-600 ease-out ${
                  revealed ? "translate-y-0 opacity-100" : "translate-y-4 opacity-0"
                }`}
              >
                <span
                  aria-hidden="true"
                  className="absolute top-2 -left-[27.5px] h-2 w-2 rounded-full bg-[var(--accent)]"
                />
                <span className="tabular-nums font-mono text-[11px] font-medium text-[#9A2832]">
                  {stage.num}
                </span>
                <h3 className="mt-0.5 text-[15px] font-semibold text-[#1A0909]">{stage.title}</h3>
                <p className="mt-1 text-[13px] leading-relaxed text-[#2E1616]">
                  {stage.body}
                </p>
                <span className="mt-1.5 block font-mono text-[11px] font-medium text-[#4B292A]">
                  {stage.detail}
                </span>
              </li>
            ))}
          </ol>
        </div>
      </div>
    </section>
  );
}
