import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { COLORS, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, SteppedHorizonGradient } from "../components/Primitives";

/**
 * Shared title lockup used identically by Scene 02 end-frame and Scene 03 hero window
 * for a seamless zero-cut pullback transition.
 */
export const AxiaraGradientLockup: React.FC<{
  logoShiftX?: number;
  logoScale?: number;
  wordmarkReveal?: number;
  taglineOpacity?: number;
  taglineY?: number;
  invertLogo?: number; // 0 = crimson, 1 = crisp ivory
}> = ({
  logoShiftX = 0,
  logoScale = 1,
  wordmarkReveal = 1,
  taglineOpacity = 1,
  taglineY = 0,
  invertLogo = 1,
}) => (
  <div
    style={{
      display: "flex",
      flexDirection: "column",
      alignItems: "center",
      justifyContent: "center",
      fontFamily: FONT_SANS,
    }}
  >
    <div
      style={{
        display: "flex",
        alignItems: "center",
        justifyContent: "center",
        gap: lerp(0, 36, wordmarkReveal),
        position: "relative",
      }}
    >
      <div
        style={{
          transform: `translateX(${logoShiftX}px) scale(${logoScale})`,
          position: "relative",
          width: 148,
          height: 148,
          flexShrink: 0,
        }}
      >
        {/* Crimson emblem fading to ivory as the oxblood strata rise behind it */}
        <BrandLogo
          size={148}
          style={{
            position: "absolute",
            inset: 0,
            opacity: 1 - invertLogo,
          }}
        />
        <BrandLogo
          size={148}
          style={{
            position: "absolute",
            inset: 0,
            opacity: invertLogo,
            filter:
              "brightness(0) invert(1) drop-shadow(0 14px 30px rgba(32,12,13,0.28))",
          }}
        />
      </div>

      {/* Clipped wordmark slide reveal */}
      <div
        style={{
          overflow: "hidden",
          display: "flex",
          alignItems: "center",
          width: lerp(0, 500, wordmarkReveal),
          padding: "20px 0 36px",
          margin: "-20px 0 -36px",
          opacity: prog(wordmarkReveal, 0.08, 0.85, EASE.outQuint),
        }}
      >
        <span
          style={{
            fontSize: 154,
            fontWeight: 600,
            letterSpacing: "-0.045em",
            lineHeight: 1.0,
            color: "#fcf9f9",
            whiteSpace: "nowrap",
            textShadow: "0 14px 40px rgba(32,12,13,0.24)",
            transform: `translateX(${lerp(-42, 0, wordmarkReveal)}px)`,
          }}
        >
          Axiara
        </span>
      </div>
    </div>

    <p
      style={{
        marginTop: 28,
        fontSize: 30,
        fontWeight: 400,
        letterSpacing: "-0.015em",
        color: "rgba(252,249,249,0.88)",
        opacity: taglineOpacity,
        transform: `translateY(${taglineY}px)`,
        textShadow: "0 4px 18px rgba(32,12,13,0.28)",
      }}
    >
      Proof, Brought Into Focus.
    </p>
  </div>
);

/**
 * 00:02.7–00:06.2 (105f) · Stepped color wipe
 * Stepped bands of Axiara's horizon palette rise from the bottom and merge into a
 * lush gradient; the emblem shifts left and reveals the crisp Axiara wordmark.
 */
export const Scene02GradientReveal: React.FC = () => {
  const frame = useCurrentFrame();

  // Rising stepped strata (0..44f), merging seamlessly into continuous gradient (28..68f)
  const wipeProgress = prog(frame, 0, 50, EASE.outExpo);
  const merge = prog(frame, 30, 74, EASE.inOutCubic);

  // Emblem starts at exact Scene 01 end size (220px -> scale 1.486 relative to 148px)
  const shrinkToLockup = prog(frame, 4, 46, EASE.inOutQuart);
  const logoScale = lerp(220 / 148, 1.0, shrinkToLockup);
  // Invert emblem from crimson to ivory once the warm/crimson bands cross the center
  const invertLogo = prog(frame, 18, 40, EASE.inOutCubic);

  // Wordmark opens cleanly beside the emblem (36..78f); flexbox naturally slides emblem left from dead center
  const wordmarkReveal = prog(frame, 34, 78, EASE.outExpo);
  const logoShiftX = 0;
  const taglineOpacity = prog(frame, 60, 88, EASE.outQuint);
  const taglineY = lerp(18, 0, prog(frame, 58, 88, EASE.outQuint));

  return (
    <AbsoluteFill style={{ backgroundColor: COLORS.bg, overflow: "hidden" }}>
      <SteppedHorizonGradient progress={wipeProgress} merge={merge} />

      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          transform: "translateY(-8px)",
        }}
      >
        <AxiaraGradientLockup
          logoShiftX={logoShiftX}
          logoScale={logoScale}
          wordmarkReveal={wordmarkReveal}
          taglineOpacity={taglineOpacity}
          taglineY={taglineY}
          invertLogo={invertLogo}
        />
      </AbsoluteFill>
    </AbsoluteFill>
  );
};
