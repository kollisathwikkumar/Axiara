import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Check, CheckCircle2, Download, Lock, ShieldCheck } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, CanvasDotGrid, GlassCardDark } from "../components/Primitives";

const TRACE_STEPS = [
  { title: "Pin input snapshot", sub: "sha256: 7d3a91c4…e209", at: 14 },
  { title: "Confirm 4 obligations", sub: "ALL_OBLIGATIONS_UNSAT", at: 44 },
  { title: "Sign HKDF-SHA256 manifest", sub: "Key scope: workspace_rls", at: 76 },
  { title: "Verify tenant isolation", sub: "PostgreSQL 17 RLS active", at: 108 },
  { title: "Render Markdown & JSON", sub: "axiara-report-8f2c.md", at: 138 },
];

const OBLIGATIONS = [
  { name: "guard_coverage", ms: "14 ms" },
  { name: "branch_expr_defined", ms: "8 ms" },
  { name: "lost_solution", ms: "21 ms" },
  { name: "spurious_solution", ms: "19 ms" },
];

/**
 * 00:41.6–00:48.6 (210f) · Persistent split view
 * Finished verified evidence page stays anchored on the right while trace,
 * signing, and export confirmation steps appear sequentially on the left.
 */
export const Scene12SplitVerifyExport: React.FC = () => {
  const frame = useCurrentFrame();

  const layoutIn = prog(frame, 0, 26, EASE.outExpo);
  const confirmIn = prog(frame, 146, 174, EASE.outExpo);
  const sheenSweep = prog(frame, 146, 192, EASE.inOutCubic);
  const outFade = prog(frame, 198, 210, EASE.inCubic);

  return (
    <AbsoluteFill
      style={{
        overflow: "hidden",
        backgroundColor: COLORS.bg,
        fontFamily: FONT_SANS,
      }}
    >
      <CanvasDotGrid opacity={0.38} />

      <div
        style={{
          position: "absolute",
          inset: "44px 56px",
          display: "grid",
          gridTemplateColumns: "560px 1fr",
          gap: 32,
          opacity: layoutIn * (1 - outFade * 0.6),
          transform: `translateY(${lerp(22, 0, layoutIn)}px)`,
        }}
      >
        {/* LEFT: Persistent Agent Trace & Export Panel */}
        <div
          style={{
            borderRadius: 28,
            backgroundColor: COLORS.surface,
            border: `1px solid ${COLORS.lineStrong}`,
            boxShadow: "0 24px 60px rgba(40,17,16,0.08)",
            padding: "30px 30px 26px",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
          }}
        >
          <div>
            {/* Panel header */}
            <div
              style={{
                display: "flex",
                alignItems: "center",
                gap: 12,
                paddingBottom: 20,
                borderBottom: `1px solid ${COLORS.line}`,
              }}
            >
              <BrandLogo size={24} />
              <div>
                <div style={{ fontSize: 18, fontWeight: 600, color: COLORS.ink, letterSpacing: "-0.02em" }}>
                  Axiara Trace &amp; Export
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 11.5, color: COLORS.inkMuted, marginTop: 2 }}>
                  run_id: 8f2c1a90 · local_only
                </div>
              </div>
            </div>

            {/* Live step-by-step publication checklist */}
            <div style={{ marginTop: 22, display: "flex", flexDirection: "column", gap: 14 }}>
              {TRACE_STEPS.map((step) => {
                const t = prog(frame, step.at, step.at + 18, EASE.outExpo);
                const done = prog(frame, step.at + 10, step.at + 22, EASE.outBack);
                return (
                  <div
                    key={step.title}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      gap: 14,
                      opacity: t,
                      transform: `translateX(${lerp(-18, 0, t)}px)`,
                      padding: "10px 12px",
                      borderRadius: 14,
                      backgroundColor: done > 0.5 ? COLORS.provedBg : COLORS.bg,
                      border: `1px solid ${done > 0.5 ? COLORS.provedBorder : COLORS.line}`,
                    }}
                  >
                    <div
                      style={{
                        width: 28,
                        height: 28,
                        borderRadius: "50%",
                        backgroundColor: done > 0.5 ? COLORS.proved : COLORS.surfaceSubtle,
                        display: "flex",
                        alignItems: "center",
                        justifyContent: "center",
                        transform: `scale(${lerp(0.6, 1, done)})`,
                        flexShrink: 0,
                      }}
                    >
                      <Check size={15} color="#fff" strokeWidth={2.8} />
                    </div>
                    <div style={{ minWidth: 0 }}>
                      <div style={{ fontSize: 15.5, fontWeight: 600, color: COLORS.ink }}>
                        {step.title}
                      </div>
                      <div style={{ fontFamily: FONT_MONO, fontSize: 12, color: COLORS.inkMuted, marginTop: 2 }}>
                        {step.sub}
                      </div>
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Confirmation card appearing once export completes */}
          <div
            style={{
              opacity: confirmIn,
              transform: `translateY(${lerp(18, 0, confirmIn)}px) scale(${lerp(0.95, 1, confirmIn)})`,
            }}
          >
            <GlassCardDark radius={20} style={{ padding: "18px 20px" }}>
              <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between", gap: 12 }}>
                <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                  <div
                    style={{
                      width: 38,
                      height: 38,
                      borderRadius: 12,
                      backgroundColor: COLORS.proved,
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "center",
                      flexShrink: 0,
                    }}
                  >
                    <Download size={18} color="#fff" />
                  </div>
                  <div>
                    <div style={{ fontSize: 15.5, fontWeight: 600, color: "#fcf9f9" }}>
                      Signed report ready
                    </div>
                    <div style={{ fontFamily: FONT_MONO, fontSize: 11.5, color: COLORS.hillWarm, marginTop: 2 }}>
                      axiara-report-8f2c.md · verified
                    </div>
                  </div>
                </div>
                <Lock size={16} color="rgba(252,249,249,0.72)" />
              </div>
            </GlassCardDark>
          </div>
        </div>

        {/* RIGHT: Finished Verified Evidence Artifact (persistent across full 7s!) */}
        <div
          style={{
            position: "relative",
            borderRadius: 28,
            backgroundColor: "#ffffff",
            border: `1.5px solid ${COLORS.provedBorder}`,
            boxShadow:
              "0 28px 72px rgba(34,104,83,0.10), 0 6px 20px rgba(40,17,16,0.06)",
            padding: "36px 42px",
            display: "flex",
            flexDirection: "column",
            justifyContent: "space-between",
            overflow: "hidden",
          }}
        >
          {/* Subtle emerald sheen sweep when signing finishes */}
          {sheenSweep > 0.01 && sheenSweep < 0.99 && (
            <div
              style={{
                position: "absolute",
                top: -80,
                bottom: -80,
                width: 240,
                left: lerp(-280, 1300, sheenSweep),
                transform: "skewX(-18deg)",
                background:
                  "linear-gradient(90deg, transparent, rgba(34,104,83,0.09), transparent)",
                pointerEvents: "none",
              }}
            />
          )}

          {/* Top status header */}
          <div>
            <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 8,
                  padding: "7px 16px",
                  borderRadius: 999,
                  backgroundColor: COLORS.provedBg,
                  border: `1.5px solid ${COLORS.provedBorder}`,
                  color: COLORS.proved,
                  fontSize: 14.5,
                  fontWeight: 600,
                }}
              >
                <CheckCircle2 size={17} strokeWidth={2.4} />
                <span>Verified</span>
                <span style={{ fontFamily: FONT_MONO, fontSize: 12.5, opacity: 0.88 }}>
                  · PROVED_SCOPED
                </span>
              </div>

              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 7,
                  fontFamily: FONT_MONO,
                  fontSize: 12.5,
                  color: COLORS.inkMuted,
                }}
              >
                <ShieldCheck size={16} color={COLORS.proved} />
                <span>LOCAL_ONLY · v4</span>
              </div>
            </div>

            <h1
              style={{
                fontSize: 34,
                fontWeight: 600,
                color: COLORS.ink,
                letterSpacing: "-0.03em",
                lineHeight: 1.16,
                margin: "22px 0 8px",
              }}
            >
              Equivalence holds under guarded real-number scope.
            </h1>
            <p style={{ fontSize: 16.5, color: COLORS.inkSecondary, margin: 0, lineHeight: 1.5 }}>
              Every branch is defined, complete, and verified by isolated Z3, SymPy, and exact Fraction re-checks.
            </p>

            {/* Equation + guarded answer comparison */}
            <div
              style={{
                display: "grid",
                gridTemplateColumns: "1fr 1fr",
                gap: 18,
                marginTop: 26,
              }}
            >
              <div
                style={{
                  padding: "18px 22px",
                  borderRadius: 18,
                  backgroundColor: COLORS.bg,
                  border: `1px solid ${COLORS.line}`,
                }}
              >
                <div style={{ fontFamily: FONT_MONO, fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: COLORS.inkMuted }}>
                  Predicate
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 22, fontWeight: 600, color: COLORS.ink, marginTop: 10 }}>
                  (x² − a²) / (x − a) = b
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 12.5, color: COLORS.accent, marginTop: 8 }}>
                  domain guard: x ≠ a
                </div>
              </div>

              <div
                style={{
                  padding: "18px 22px",
                  borderRadius: 18,
                  backgroundColor: COLORS.provedBg,
                  border: `1px solid ${COLORS.provedBorder}`,
                }}
              >
                <div style={{ fontFamily: FONT_MONO, fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: COLORS.proved }}>
                  Verified Solution
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 17.5, fontWeight: 600, color: COLORS.ink, marginTop: 10, lineHeight: 1.55 }}>
                  <div>b ≠ 2a &nbsp;→&nbsp; x = b − a</div>
                  <div>b = 2a &nbsp;→&nbsp; no real solution</div>
                </div>
              </div>
            </div>

            {/* 4 formal obligations table */}
            <div style={{ marginTop: 26 }}>
              <div style={{ fontFamily: FONT_MONO, fontSize: 11.5, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: COLORS.inkMuted, marginBottom: 10 }}>
                Formal Obligations · Kleene 3-Valued Logic
              </div>
              <div
                style={{
                  display: "grid",
                  gridTemplateColumns: "1fr 1fr",
                  gap: 10,
                }}
              >
                {OBLIGATIONS.map((ob) => (
                  <div
                    key={ob.name}
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                      padding: "12px 16px",
                      borderRadius: 14,
                      backgroundColor: COLORS.bg,
                      border: `1px solid ${COLORS.line}`,
                      fontFamily: FONT_MONO,
                      fontSize: 13.5,
                    }}
                  >
                    <span style={{ color: COLORS.ink, fontWeight: 500 }}>{ob.name}</span>
                    <span style={{ display: "flex", alignItems: "center", gap: 10 }}>
                      <span style={{ color: COLORS.inkMuted, fontSize: 12 }}>{ob.ms}</span>
                      <span style={{ color: COLORS.proved, fontWeight: 700, fontSize: 12 }}>UNSAT</span>
                    </span>
                  </div>
                ))}
              </div>
            </div>

            {/* Assumptions & scope boundary card (fills vertical rhythm authentically) */}
            <div
              style={{
                marginTop: 22,
                display: "grid",
                gridTemplateColumns: "1.1fr 1fr",
                gap: 16,
              }}
            >
              <div
                style={{
                  padding: "18px 20px",
                  borderRadius: 18,
                  backgroundColor: COLORS.bg,
                  border: `1px solid ${COLORS.line}`,
                }}
              >
                <div style={{ fontFamily: FONT_MONO, fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: COLORS.inkMuted, marginBottom: 8 }}>
                  Recorded Assumptions
                </div>
                <div style={{ fontSize: 13.5, color: COLORS.inkSecondary, lineHeight: 1.65 }}>
                  <div>• Variables range over real numbers ℝ</div>
                  <div>• Denominator <span style={{ fontFamily: FONT_MONO, color: COLORS.ink }}>x − a ≠ 0</span> enforced locally</div>
                  <div>• Witness arithmetic: exact <span style={{ fontFamily: FONT_MONO, color: COLORS.ink }}>Fraction</span></div>
                </div>
              </div>

              <div
                style={{
                  padding: "18px 20px",
                  borderRadius: 18,
                  backgroundColor: COLORS.bg,
                  border: `1px solid ${COLORS.line}`,
                }}
              >
                <div style={{ fontFamily: FONT_MONO, fontSize: 11, fontWeight: 600, letterSpacing: "0.08em", textTransform: "uppercase", color: COLORS.inkMuted, marginBottom: 8 }}>
                  Not Established (Honest Scope)
                </div>
                <div style={{ fontSize: 13.5, color: COLORS.inkSecondary, lineHeight: 1.6 }}>
                  Bounded to univariate rational real claims. Signatures prove byte integrity, not external truth.
                </div>
              </div>
            </div>

            {/* Subtle verification metadata strip */}
            <div
              style={{
                marginTop: 18,
                padding: "12px 18px",
                borderRadius: 14,
                backgroundColor: "rgba(236,244,241,0.52)",
                border: `1px solid ${COLORS.provedBorder}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "space-between",
                fontFamily: FONT_MONO,
                fontSize: 12,
                color: COLORS.inkSecondary,
              }}
            >
              <span>engine: <strong style={{ color: COLORS.ink }}>axiara-algebra-v2 / z3 + sympy</strong></span>
              <span>wall_time: <strong style={{ color: COLORS.proved }}>62 ms</strong></span>
            </div>
          </div>

          {/* Bottom lineage & signature bar */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              paddingTop: 20,
              borderTop: `1px solid ${COLORS.line}`,
              fontFamily: FONT_MONO,
              fontSize: 12.5,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 8, color: COLORS.inkSecondary }}>
              {["SRC", "SNAP", "POL", "CLM", "EVD"].map((node, i) => (
                <React.Fragment key={node}>
                  <span
                    style={{
                      padding: "3px 9px",
                      borderRadius: 6,
                      backgroundColor: i === 4 ? COLORS.provedBg : COLORS.bg,
                      border: `1px solid ${i === 4 ? COLORS.provedBorder : COLORS.lineStrong}`,
                      color: i === 4 ? COLORS.proved : COLORS.ink,
                      fontWeight: 600,
                    }}
                  >
                    {node}
                  </span>
                  {i < 4 && <span style={{ color: COLORS.inkMuted }}>→</span>}
                </React.Fragment>
              ))}
            </div>

            <div style={{ color: COLORS.inkMuted }}>
              sig: <span style={{ color: COLORS.ink }}>hkdf:9f4c…e2a1</span>
            </div>
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
