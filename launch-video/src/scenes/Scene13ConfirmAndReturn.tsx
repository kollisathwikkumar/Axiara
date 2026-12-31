import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { PixelLogo, SteppedHorizonGradient } from "../components/Primitives";

/**
 * 00:48.6–00:54.8 (186f) · Status to brand gradient
 * A crisp pine-green verification confirmation appears on white. The opening
 * stepped-horizon gradient rises and melts back across the frame, and the
 * Axiara mark forms via pixel convergence at center beside the wordmark.
 */
export const Scene13ConfirmAndReturn: React.FC = () => {
  const frame = useCurrentFrame();

  // Phase 1 (0..62f): Green confirmation on pure cloud-white
  const badgePop = prog(frame, 4, 24, EASE.outBack);
  const checkDraw = prog(frame, 12, 34, EASE.outExpo);
  const textIn = prog(frame, 20, 40, EASE.outQuint);
  const ringPulse = prog(frame, 16, 56, EASE.outExpo);
  const statusOut = prog(frame, 58, 78, EASE.inCubic);

  // Phase 2 (54..122f): Opening stepped-horizon gradient rises & merges back
  const wipeProgress = prog(frame, 54, 102, EASE.outExpo);
  const merge = prog(frame, 80, 126, EASE.inOutCubic);

  // Phase 3 (94..186f): Pixel convergence forms ivory Axiara mark at dead center, then wordmark opens beside it
  const solidFade = prog(frame, 144, 164, EASE.inOutCubic);
  const wordmarkOpen = prog(frame, 134, 168, EASE.outExpo);
  const logoShiftX = 0;
  const taglineIn = prog(frame, 152, 176, EASE.outQuint);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.pureWhite,
        overflow: "hidden",
        fontFamily: FONT_SANS,
      }}
    >
      {/* Subtle pine-green ambient halo behind confirmation */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(circle at 50% 48%, rgba(34,104,83,0.09) 0%, transparent 56%)",
          opacity: 1 - statusOut,
        }}
      />

      {/* Phase 1: Sculptural pine-green confirmation on white */}
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          opacity: 1 - statusOut,
          transform: `scale(${lerp(1, 0.94, statusOut)})`,
        }}
      >
        <div
          style={{
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            gap: 28,
          }}
        >
          <div style={{ position: "relative", width: 152, height: 152 }}>
            {ringPulse > 0.01 && ringPulse < 0.99 && (
              <div
                style={{
                  position: "absolute",
                  inset: -20,
                  borderRadius: "50%",
                  border: `2px solid rgba(34,104,83,${((1 - ringPulse) * 0.45).toFixed(3)})`,
                  transform: `scale(${lerp(0.75, 1.48, ringPulse)})`,
                }}
              />
            )}
            <div
              style={{
                width: 152,
                height: 152,
                borderRadius: "50%",
                backgroundColor: COLORS.proved,
                boxShadow:
                  "0 28px 64px rgba(34,104,83,0.28), inset 0 2px 0 rgba(255,255,255,0.28)",
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                transform: `scale(${badgePop})`,
              }}
            >
              <svg width="74" height="74" viewBox="0 0 64 64" fill="none">
                <path
                  d="M15 33.5L26.5 45L49.5 20"
                  stroke="#ffffff"
                  strokeWidth="6.5"
                  strokeLinecap="round"
                  strokeLinejoin="round"
                  pathLength={1}
                  strokeDasharray="1"
                  strokeDashoffset={1 - checkDraw}
                />
              </svg>
            </div>
          </div>

          <div
            style={{
              textAlign: "center",
              opacity: textIn,
              transform: `translateY(${lerp(18, 0, textIn)}px)`,
            }}
          >
            <div
              style={{
                fontSize: 64,
                fontWeight: 600,
                letterSpacing: "-0.04em",
                color: COLORS.ink,
                lineHeight: 1.04,
              }}
            >
              Verified
            </div>
            <div
              style={{
                marginTop: 12,
                display: "inline-flex",
                alignItems: "center",
                gap: 10,
                padding: "7px 18px",
                borderRadius: 999,
                backgroundColor: COLORS.provedBg,
                border: `1px solid ${COLORS.provedBorder}`,
                fontFamily: FONT_MONO,
                fontSize: 15,
                fontWeight: 600,
                color: COLORS.proved,
              }}
            >
              PROVED_SCOPED · All 4 obligations hold
            </div>
          </div>
        </div>
      </AbsoluteFill>

      {/* Phase 2: Opening stepped-horizon gradient returns across white */}
      <SteppedHorizonGradient progress={wipeProgress} merge={merge} />

      {/* Phase 3: Pixel-assembled ivory Axiara mark + wordmark + tagline */}
      {frame >= 88 && (
        <AbsoluteFill
          style={{
            alignItems: "center",
            justifyContent: "center",
            transform: "translateY(-10px)",
          }}
        >
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              gap: lerp(0, 34, wordmarkOpen),
            }}
          >
            <div
              style={{
                transform: `translateX(${logoShiftX}px)`,
                filter: "drop-shadow(0 16px 36px rgba(32,12,13,0.28))",
              }}
            >
              <PixelLogo
                size={156}
                frame={frame}
                startFrame={90}
                gatherDuration={44}
                colorOverride="#fcf9f9"
                gapRatio={0.14}
                solidFade={solidFade}
                showGuideDot
              />
            </div>

            <div
              style={{
                overflow: "hidden",
                width: lerp(0, 468, wordmarkOpen),
                padding: "20px 0 36px",
                margin: "-20px 0 -36px",
                opacity: prog(wordmarkOpen, 0.08, 0.85, EASE.outQuint),
              }}
            >
              <span
                style={{
                  fontSize: 148,
                  fontWeight: 600,
                  letterSpacing: "-0.045em",
                  lineHeight: 1.0,
                  color: "#fcf9f9",
                  whiteSpace: "nowrap",
                  textShadow: "0 14px 40px rgba(32,12,13,0.24)",
                  display: "block",
                  transform: `translateX(${lerp(-38, 0, wordmarkOpen)}px)`,
                }}
              >
                Axiara
              </span>
            </div>
          </div>

          <div
            style={{
              marginTop: 28,
              textAlign: "center",
              opacity: taglineIn,
              transform: `translateY(${lerp(18, 0, taglineIn)}px)`,
            }}
          >
            <div
              style={{
                fontSize: 32,
                fontWeight: 400,
                letterSpacing: "-0.015em",
                color: "rgba(252,249,249,0.92)",
                textShadow: "0 4px 18px rgba(32,12,13,0.28)",
              }}
            >
              Proof, Brought Into Focus.
            </div>
            <div
              style={{
                marginTop: 14,
                fontFamily: FONT_MONO,
                fontSize: 14,
                letterSpacing: "0.1em",
                textTransform: "uppercase",
                color: "rgba(252,249,249,0.68)",
              }}
            >
              Algebra · Read-Only SQL · Signed Evidence
            </div>
          </div>
        </AbsoluteFill>
      )}
    </AbsoluteFill>
  );
};
