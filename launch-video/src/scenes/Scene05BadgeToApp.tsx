import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Clock, LogOut, Settings } from "lucide-react";
import { COLORS, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, GlassPill, MeadowBackground } from "../components/Primitives";
import { AxiaraComposer } from "../components/AxiaraComposer";

/**
 * Shared floating /ask header used across Scenes 05, 06, 07 for zero-cut continuity.
 */
export const AskHeader: React.FC<{
  leftPillOpacity?: number;
  rightPillsOpacity?: number;
  historyHighlight?: number;
}> = ({
  leftPillOpacity = 1,
  rightPillsOpacity = 1,
  historyHighlight = 0,
}) => (
  <div
    style={{
      position: "absolute",
      top: 0,
      left: 0,
      right: 0,
      height: 88,
      padding: "0 48px",
      display: "flex",
      alignItems: "center",
      justifyContent: "space-between",
      zIndex: 25,
    }}
  >
    <GlassPill style={{ opacity: leftPillOpacity, padding: "0 18px 0 14px" }}>
      <BrandLogo size={20} />
      <span style={{ fontWeight: 600, letterSpacing: "-0.015em" }}>Axiara</span>
    </GlassPill>

    <div
      style={{
        display: "flex",
        alignItems: "center",
        gap: 10,
        opacity: rightPillsOpacity,
      }}
    >
      <GlassPill
        style={{
          fontSize: 14,
          ...(historyHighlight > 0.01
            ? {
                background: `linear-gradient(150deg, rgba(255,252,251,${lerp(0.78, 0.96, historyHighlight)}) 0%, rgba(249,236,236,${lerp(0.60, 0.92, historyHighlight)}) 100%)`,
                border: `1px solid rgba(176,62,71,${lerp(0.2, 0.55, historyHighlight)})`,
                boxShadow: `0 0 0 ${historyHighlight * 4}px rgba(176,62,71,0.16), 0 8px 24px rgba(32,12,13,0.12)`,
              }
            : {}),
        }}
      >
        <Clock size={15} color={historyHighlight > 0.4 ? COLORS.accent : COLORS.ink} />
        <span>History</span>
      </GlassPill>
      <GlassPill style={{ fontSize: 14 }}>
        <Settings size={15} />
        <span>Settings</span>
      </GlassPill>
      <GlassPill style={{ fontSize: 14 }}>
        <LogOut size={15} />
        <span>Sign out</span>
      </GlassPill>
    </div>
  </div>
);

/**
 * 00:13.8–00:18.3 (135f) · Badge to corner icon
 * The dark "Axiara is Verifying" badge breathes at center, contracts into a
 * compact circular emblem, and glides to the top-left corner of the live /ask workspace.
 */
export const Scene05BadgeToApp: React.FC = () => {
  const frame = useCurrentFrame();

  // Phase 1 (0..48): Badge settles & shimmers as "Axiara is Verifying"
  const badgeIn = prog(frame, 0, 20, EASE.outBack);
  // Phase 2 (48..76): Horizontal contraction to tight circular emblem
  const contract = prog(frame, 48, 76, EASE.inOutQuart);
  // Phase 3 (70..112): Move diagonally to top-left corner pill (x: 48+14+10 = 72, y: 44)
  const move = prog(frame, 70, 114, EASE.inOutQuart);

  // Underlying /ask meadow workspace fades smoothly in while badge travels
  const appReveal = prog(frame, 64, 112, EASE.outQuint);
  const composerIn = prog(frame, 86, 124, EASE.outExpo);

  // Badge geometry & position
  const startW = 356;
  const startH = 74;
  const endSize = 44;
  const badgeW = lerp(startW, 74, contract);
  const finalW = lerp(badgeW, endSize, move);
  const finalH = lerp(startH, endSize, move);

  const cx = lerp(960, 74, move);
  const cy = lerp(540, 44, move);

  // Shimmer position across badge text
  const shimmerX = lerp(-120, 380, prog(frame, 10, 56, EASE.inOutCubic));

  // Transition seamlessly from floating dark icon into the frosted header pill
  const cornerSwap = prog(frame, 108, 128, EASE.inOutCubic);

  // Animated dots "..."
  const dotCount = Math.floor((frame / 8) % 4);

  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, overflow: "hidden" }}>
      {/* Live /ask meadow workspace fading up underneath */}
      <div style={{ position: "absolute", inset: 0, opacity: appReveal }}>
        <MeadowBackground scale={lerp(1.06, 1.0, appReveal)} darkBottom={0.52} />
        <AskHeader
          leftPillOpacity={cornerSwap}
          rightPillsOpacity={prog(frame, 92, 122, EASE.outQuint)}
        />

        {/* Hero prompt headline & frosted composer */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            paddingBottom: 60,
            fontFamily: FONT_SANS,
          }}
        >
          <h1
            style={{
              fontSize: 54,
              fontWeight: 600,
              letterSpacing: "-0.036em",
              color: COLORS.ink,
              margin: "0 0 34px",
              opacity: composerIn,
              transform: `translateY(${lerp(24, 0, composerIn)}px)`,
            }}
          >
            What would you like to verify?
          </h1>
          <div
            style={{
              opacity: composerIn,
              transform: `translateY(${lerp(36, 0, composerIn)}px) scale(${lerp(0.95, 1, composerIn)})`,
            }}
          >
            <AxiaraComposer width={920} minBodyHeight={96} />
          </div>
        </div>
      </div>

      {/* Traveling dark "Axiara is Verifying" badge -> corner icon */}
      <div
        style={{
          position: "absolute",
          left: cx - finalW / 2,
          top: cy - finalH / 2,
          width: finalW,
          height: finalH,
          borderRadius: 999,
          backgroundColor: COLORS.ink,
          border: "1px solid rgba(255,244,242,0.22)",
          boxShadow: `0 ${lerp(24, 8, move)}px ${lerp(64, 22, move)}px rgba(24,8,8,${lerp(0.32, 0.16, move)}), inset 0 1px 0 rgba(255,255,255,0.24)`,
          display: "flex",
          alignItems: "center",
          justifyContent: contract > 0.5 ? "center" : "flex-start",
          paddingLeft: lerp(22, 0, contract),
          paddingRight: lerp(26, 0, contract),
          gap: lerp(14, 0, contract),
          overflow: "hidden",
          transform: `scale(${badgeIn})`,
          opacity: 1 - cornerSwap,
          zIndex: 40,
        }}
      >
        {/* Subtle shimmer sweep while verifying */}
        <div
          style={{
            position: "absolute",
            top: 0,
            bottom: 0,
            width: 110,
            left: shimmerX,
            background:
              "linear-gradient(90deg, transparent, rgba(226,161,135,0.18), transparent)",
            opacity: 1 - contract,
            pointerEvents: "none",
          }}
        />

        <div
          style={{
            transform: `rotate(${frame * 1.4 * (1 - move)}deg)`,
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            flexShrink: 0,
          }}
        >
          <BrandLogo
            size={lerp(32, 22, move)}
            style={{ filter: "brightness(0) invert(1)" }}
          />
        </div>

        <div
          style={{
            overflow: "hidden",
            whiteSpace: "nowrap",
            opacity: 1 - prog(frame, 46, 62, EASE.inCubic),
            width: lerp(248, 0, contract),
            fontFamily: FONT_SANS,
            fontSize: 24,
            fontWeight: 500,
            letterSpacing: "-0.02em",
            color: "#fcf9f9",
            display: "flex",
            alignItems: "center",
          }}
        >
          <span>Axiara is Verifying</span>
          <span
            style={{
              display: "inline-block",
              width: 24,
              color: COLORS.hillWarm,
              marginLeft: 2,
            }}
          >
            {".".repeat(dotCount)}
          </span>
        </div>
      </div>
    </AbsoluteFill>
  );
};
