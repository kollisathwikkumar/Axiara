import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Check, ChevronRight, Loader2 } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, GlassCardLight, MeadowBackground } from "../components/Primitives";

interface StepItem {
  num: string;
  title: string;
  summary: string;
  timing: string;
  lines: string[];
  openAt: number;
  doneAt: number;
  collapseAt: number;
}

const STEPS: StepItem[] = [
  {
    num: "01",
    title: "Parse restricted AST",
    summary: "x − a guard preserved",
    timing: "12 ms",
    lines: [
      "No eval() or raw sympify() — grammar allowlist OK",
      "Extracted denominator before canceling: (x − a)",
    ],
    openAt: 2,
    doneAt: 24,
    collapseAt: 28,
  },
  {
    num: "02",
    title: "Enforce Shield policy",
    summary: "LOCAL_ONLY · v4",
    timing: "4 ms",
    lines: [
      "NFKC / zero-width scan: 0 secrets, 0 PII hits",
      "Decision: LOCAL_ONLY · egress_allowed = false",
    ],
    openAt: 28,
    doneAt: 50,
    collapseAt: 54,
  },
  {
    num: "03",
    title: "Run isolated Z3 + SymPy",
    summary: "4/4 obligations UNSAT",
    timing: "62 ms",
    lines: [
      "guard_coverage: UNSAT (14 ms) · branch_expr_defined: UNSAT (8 ms)",
      "lost_solution: UNSAT (21 ms) · spurious_solution: UNSAT (19 ms)",
    ],
    openAt: 54,
    doneAt: 84,
    collapseAt: 88,
  },
  {
    num: "04",
    title: "Re-check witness & sign manifest",
    summary: "HKDF-SHA256 signed",
    timing: "11 ms",
    lines: [
      "Kleene 3-valued real-domain check matched exact Fractions",
      "Signed manifest: sha256 9f4c2b80…e2a1 · RLS active",
    ],
    openAt: 88,
    doneAt: 112,
    collapseAt: 999,
  },
];

/**
 * 00:35.7–00:39.8 (123f) · Progressive disclosure
 * Axiara fills the isolated verification trace panel line by line.
 * Completed steps collapse smoothly into concise verified rows as the next opens.
 */
export const Scene10ProgressDisclosure: React.FC = () => {
  const frame = useCurrentFrame();

  const cardIn = prog(frame, 0, 18, EASE.outExpo);
  const doneCount = STEPS.filter((s) => frame >= s.doneAt).length;
  const barProg = prog(frame, 4, 114, EASE.inOutCubic);

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <MeadowBackground darkBottom={0.5} blur={10} scale={1.06} />
      <div
        style={{
          position: "absolute",
          inset: 0,
          backgroundColor: "rgba(247,243,242,0.34)",
        }}
      />

      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          fontFamily: FONT_SANS,
        }}
      >
        <GlassCardLight
          radius={30}
          style={{
            width: 980,
            padding: "36px 40px 32px",
            opacity: cardIn,
            transform: `translateY(${lerp(24, 0, cardIn)}px) scale(${lerp(0.96, 1, cardIn)})`,
          }}
        >
          {/* Header */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              marginBottom: 20,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
              <div
                style={{
                  width: 42,
                  height: 42,
                  borderRadius: 12,
                  backgroundColor: COLORS.ink,
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "center",
                }}
              >
                <BrandLogo
                  size={24}
                  style={{ filter: "brightness(0) invert(1)" }}
                />
              </div>
              <div>
                <div style={{ fontSize: 21, fontWeight: 600, color: COLORS.ink, letterSpacing: "-0.02em" }}>
                  Isolated verification trace
                </div>
                <div style={{ fontFamily: FONT_MONO, fontSize: 12.5, color: COLORS.inkMuted, marginTop: 2 }}>
                  (x² − a²) / (x − a) = b · guarded real-domain check
                </div>
              </div>
            </div>

            <div
              style={{
                fontFamily: FONT_MONO,
                fontSize: 13,
                fontWeight: 600,
                color: doneCount === 4 ? COLORS.proved : COLORS.accent,
                backgroundColor: doneCount === 4 ? COLORS.provedBg : COLORS.accentSoft,
                border: `1px solid ${doneCount === 4 ? COLORS.provedBorder : "rgba(176,62,71,0.28)"}`,
                padding: "6px 14px",
                borderRadius: 999,
              }}
            >
              {doneCount} / 4 steps
            </div>
          </div>

          {/* Crisp linear progress rail */}
          <div
            style={{
              height: 4,
              borderRadius: 999,
              backgroundColor: COLORS.line,
              overflow: "hidden",
              marginBottom: 22,
            }}
          >
            <div
              style={{
                height: "100%",
                width: `${barProg * 100}%`,
                background:
                  doneCount === 4
                    ? COLORS.proved
                    : `linear-gradient(90deg, ${COLORS.accent}, ${COLORS.proved})`,
                borderRadius: 999,
              }}
            />
          </div>

          {/* Progressive disclosure rows */}
          <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
            {STEPS.map((step) => {
              const visible = prog(frame, step.openAt, step.openAt + 10, EASE.outQuint);
              if (visible <= 0.01) return null;

              const isDone = frame >= step.doneAt;
              const openAmount =
                prog(frame, step.openAt, step.openAt + 12, EASE.outExpo) *
                (1 - prog(frame, step.collapseAt, step.collapseAt + 14, EASE.inOutQuart));
              const bodyH = openAmount * 84;
              const rot = openAmount * 90;

              return (
                <div
                  key={step.num}
                  style={{
                    borderRadius: 18,
                    border: `1px solid ${
                      isDone
                        ? COLORS.provedBorder
                        : openAmount > 0.2
                          ? "rgba(176,62,71,0.34)"
                          : COLORS.line
                    }`,
                    backgroundColor: isDone
                      ? "rgba(236,244,241,0.68)"
                      : "rgba(255,255,255,0.72)",
                    padding: "14px 20px",
                    opacity: visible,
                    overflow: "hidden",
                  }}
                >
                  {/* Summary header row */}
                  <div
                    style={{
                      display: "flex",
                      alignItems: "center",
                      justifyContent: "space-between",
                    }}
                  >
                    <div style={{ display: "flex", alignItems: "center", gap: 12 }}>
                      <ChevronRight
                        size={16}
                        color={COLORS.inkMuted}
                        style={{ transform: `rotate(${rot}deg)` }}
                      />
                      <span
                        style={{
                          fontFamily: FONT_MONO,
                          fontSize: 12,
                          fontWeight: 600,
                          color: isDone ? COLORS.proved : COLORS.accent,
                        }}
                      >
                        {step.num}
                      </span>
                      <span style={{ fontSize: 17, fontWeight: 600, color: COLORS.ink }}>
                        {step.title}
                      </span>
                    </div>

                    <div style={{ display: "flex", alignItems: "center", gap: 14 }}>
                      {isDone && (
                        <span style={{ fontFamily: FONT_MONO, fontSize: 12.5, color: COLORS.proved }}>
                          {step.summary}
                        </span>
                      )}
                      <span style={{ fontFamily: FONT_MONO, fontSize: 12, color: COLORS.inkMuted, minWidth: 52, textAlign: "right" }}>
                        {isDone ? step.timing : "…"}
                      </span>
                      {isDone ? (
                        <div
                          style={{
                            width: 24,
                            height: 24,
                            borderRadius: "50%",
                            backgroundColor: COLORS.proved,
                            display: "flex",
                            alignItems: "center",
                            justifyContent: "center",
                          }}
                        >
                          <Check size={14} color="#fff" strokeWidth={2.8} />
                        </div>
                      ) : (
                        <Loader2
                          size={20}
                          color={COLORS.accent}
                          style={{ transform: `rotate(${frame * 12}deg)` }}
                        />
                      )}
                    </div>
                  </div>

                  {/* Collapsible detail body */}
                  {bodyH > 1 && (
                    <div
                      style={{
                        height: bodyH,
                        overflow: "hidden",
                        opacity: openAmount,
                      }}
                    >
                      <div
                        style={{
                          paddingTop: 14,
                          paddingLeft: 28,
                          display: "flex",
                          flexDirection: "column",
                          gap: 8,
                          fontFamily: FONT_MONO,
                          fontSize: 13.5,
                          color: COLORS.inkSecondary,
                        }}
                      >
                        {step.lines.map((ln, idx) => {
                          const lineProg = prog(
                            frame,
                            step.openAt + 5 + idx * 8,
                            step.openAt + 14 + idx * 8,
                            EASE.outQuint
                          );
                          return (
                            <div
                              key={ln}
                              style={{
                                opacity: lineProg,
                                transform: `translateY(${lerp(8, 0, lineProg)}px)`,
                                display: "flex",
                                alignItems: "center",
                                gap: 10,
                              }}
                            >
                              <span
                                style={{
                                  width: 6,
                                  height: 6,
                                  borderRadius: "50%",
                                  backgroundColor: COLORS.accent,
                                  flexShrink: 0,
                                }}
                              />
                              <span>{ln}</span>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>
        </GlassCardLight>
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
