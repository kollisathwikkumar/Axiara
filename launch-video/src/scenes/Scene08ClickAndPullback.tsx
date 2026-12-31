import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Database, ShieldCheck, Sigma, XCircle } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp, typedText } from "../theme";
import { GlassCardDark, GlassCardLight, MeadowBackground, VectorCursor } from "../components/Primitives";
import { AxiaraComposer, type ComposerAttachment } from "../components/AxiaraComposer";
import { AskHeader } from "./Scene05BadgeToApp";

const PROMPT =
  "Verify (x² − a²) / (x − a) = b with proposed answer x = b − a.";

const ATTACHMENTS: ComposerAttachment[] = [
  { name: "claim_rational.tex", meta: "AST", icon: <Sigma size={15} color={COLORS.hillWarm} /> },
  { name: "ghcn-sample.csv", meta: "4 rows", icon: <Database size={15} color={COLORS.hillWarm} /> },
  { name: "policy_local.json", meta: "v4", icon: <ShieldCheck size={15} color={COLORS.hillWarm} /> },
];

/**
 * 00:28.6–00:32.7 (123f) · Click and pullback
 * Prompt types beneath docked attachments, camera pushes tight into the crimson
 * send arrow as the pointer clicks it, then pulls back to reveal the user bubble
 * and the emerging frosted DISPROVED draft card catching the spurious root.
 */
export const Scene08ClickAndPullback: React.FC = () => {
  const frame = useCurrentFrame();

  const text = typedText(PROMPT, frame, 0, 34);
  const showCaret = frame < 44 && Math.floor(frame / 7) % 2 === 0;

  // Push-in tightly onto circular send arrow (bottom-right of centered 920px composer)
  // Composer sits at left=500, top~505 -> send arrow center ~ (1378, 692)
  const zoomIn = prog(frame, 20, 56, EASE.inOutQuart);
  const click = prog(frame, 58, 63, EASE.sharp) * (1 - prog(frame, 63, 70, EASE.sharp));
  const ripple = prog(frame, 58, 80, EASE.outExpo);
  const pullBack = prog(frame, 68, 98, EASE.outExpo);

  const camScale = lerp(1.07, 2.35, zoomIn) - lerp(0, 1.35, pullBack);
  const focusX = lerp(960, 1378, zoomIn - pullBack);
  const focusY = lerp(580, 668, zoomIn - pullBack);

  const cursorMove = prog(frame, 26, 56, EASE.inOutCubic);
  const cursorX = lerp(1080, 1378, cursorMove);
  const cursorY = lerp(590, 668, cursorMove);

  const sent = frame >= 64;
  const draftReveal = prog(frame, 72, 108, EASE.outExpo);

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          transformOrigin: `${focusX}px ${focusY}px`,
          transform: `scale(${camScale})`,
        }}
      >
        <MeadowBackground darkBottom={0.56} />
        <AskHeader />

        {/* Conversation draft appearing on pullback */}
        {sent && (
          <div
            style={{
              position: "absolute",
              top: 162,
              left: 0,
              right: 0,
              display: "flex",
              flexDirection: "column",
              alignItems: "center",
              gap: 24,
              opacity: draftReveal,
              transform: `translateY(${lerp(28, 0, draftReveal)}px)`,
              fontFamily: FONT_SANS,
            }}
          >
            {/* Right-aligned dark glass user prompt bubble */}
            <div style={{ width: 920, display: "flex", justifyContent: "flex-end" }}>
              <GlassCardDark radius={22} style={{ padding: "18px 24px", maxWidth: 680 }}>
                <div style={{ fontSize: 18, color: "#fcf6f5", lineHeight: 1.45 }}>
                  {PROMPT}
                </div>
                <div
                  style={{
                    marginTop: 10,
                    fontFamily: FONT_MONO,
                    fontSize: 12,
                    color: COLORS.hillWarm,
                  }}
                >
                  claim_rational.tex · ghcn-sample.csv · policy_local.json
                </div>
              </GlassCardDark>
            </div>

            {/* Frosted light draft card flagging the spurious root */}
            <GlassCardLight radius={26} style={{ width: 920, padding: "28px 34px" }}>
              <div
                style={{
                  display: "flex",
                  alignItems: "center",
                  justifyContent: "space-between",
                  marginBottom: 14,
                }}
              >
                <h2 style={{ fontSize: 24, fontWeight: 600, color: COLORS.ink, margin: 0, letterSpacing: "-0.02em" }}>
                  Spurious root violates denominator guard
                </h2>
                <span
                  style={{
                    display: "inline-flex",
                    alignItems: "center",
                    gap: 6,
                    padding: "5px 13px",
                    borderRadius: 999,
                    backgroundColor: COLORS.disprovedBg,
                    border: `1px solid ${COLORS.disprovedBorder}`,
                    color: COLORS.disproved,
                    fontSize: 13,
                    fontWeight: 600,
                  }}
                >
                  <XCircle size={15} /> Issue found
                </span>
              </div>

              <div
                style={{
                  borderRadius: 16,
                  padding: "16px 20px",
                  backgroundColor: "rgba(249,235,237,0.82)",
                  border: `1px solid ${COLORS.disprovedBorder}`,
                  display: "flex",
                  flexDirection: "column",
                  gap: 6,
                }}
              >
                <span
                  style={{
                    fontFamily: FONT_MONO,
                    fontSize: 11.5,
                    fontWeight: 600,
                    letterSpacing: "0.08em",
                    textTransform: "uppercase",
                    color: COLORS.disproved,
                  }}
                >
                  Counterexample · Exact Fraction re-check
                </span>
                <span style={{ fontSize: 17, color: COLORS.ink, fontFamily: FONT_MONO }}>
                  a = 1, b = 2 → x = 1 &nbsp;|&nbsp; (x − a) = 0 (undefined)
                </span>
              </div>

              <p style={{ marginTop: 14, marginBottom: 0, fontSize: 15, color: COLORS.inkSecondary }}>
                Proposed <span style={{ fontFamily: FONT_MONO }}>x = b − a</span> fails when <strong style={{ color: COLORS.ink }}>b = 2a</strong>. Add a domain guard and re-verify.
              </p>
            </GlassCardLight>
          </div>
        )}

        {/* Composer at bottom */}
        <div
          style={{
            position: "absolute",
            left: 500,
            top: lerp(480, 720, pullBack),
            zIndex: 20,
          }}
        >
          <AxiaraComposer
            width={920}
            attachments={ATTACHMENTS}
            promptText={sent ? "" : text}
            showCaret={!sent && showCaret}
            sendActive={!sent && text.length > 0}
            sendPress={click}
            sendGlow={click > 0 ? 1 : prog(frame, 36, 56, EASE.outQuint) * 0.5}
            minBodyHeight={88}
          />
        </div>

        <VectorCursor
          x={cursorX}
          y={cursorY}
          clicking={click}
          ripple={ripple}
          opacity={prog(frame, 22, 34) * (1 - prog(frame, 74, 92))}
          scale={lerp(1, 0.52, zoomIn - pullBack)}
        />
      </div>
    </AbsoluteFill>
  );
};
