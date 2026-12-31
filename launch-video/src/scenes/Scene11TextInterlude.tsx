import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { COLORS, FONT_SANS, EASE, prog, lerp } from "../theme";

/**
 * 00:39.8–00:41.6 (54f) · Brief text interlude
 * Clean editorial breath separating the verification log from the finished proof.
 */
export const Scene11TextInterlude: React.FC = () => {
  const frame = useCurrentFrame();

  const line1 = prog(frame, 4, 20, EASE.outExpo);
  const line2 = prog(frame, 14, 30, EASE.outExpo);
  const dot = prog(frame, 24, 36, EASE.outBack);
  const out = prog(frame, 42, 54, EASE.inCubic);

  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.bg,
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
        fontFamily: FONT_SANS,
      }}
    >
      {/* Subtle warm radial atmosphere */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(ellipse 64% 58% at 50% 50%, rgba(226,161,135,0.18), transparent 70%)",
        }}
      />

      <div
        style={{
          textAlign: "center",
          opacity: 1 - out,
          transform: `translateY(${lerp(0, -18, out)}px)`,
        }}
      >
        <div
          style={{
            fontSize: 82,
            fontWeight: 500,
            lineHeight: 1.06,
            letterSpacing: "-0.04em",
            color: COLORS.ink,
          }}
        >
          <div
            style={{
              opacity: line1,
              transform: `translateY(${lerp(28, 0, line1)}px)`,
            }}
          >
            From plain English
          </div>
          <div
            style={{
              opacity: line2,
              transform: `translateY(${lerp(28, 0, line2)}px)`,
            }}
          >
            <span>to signed proof</span>
            <span
              style={{
                display: "inline-block",
                width: 18,
                height: 18,
                marginLeft: 8,
                borderRadius: 4,
                backgroundColor: COLORS.accent,
                verticalAlign: "baseline",
                transform: `scale(${dot})`,
              }}
            />
          </div>
        </div>
      </div>
    </AbsoluteFill>
  );
};
