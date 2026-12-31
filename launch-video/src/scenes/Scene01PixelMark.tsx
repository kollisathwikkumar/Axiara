import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { COLORS, EASE, prog, lerp } from "../theme";
import { PixelLogo } from "../components/Primitives";

/**
 * 00:00.0–00:02.7 (81f) · Pixel assembly
 * A single crimson dot sets the scale on warm cloud-ivory, faint precision
 * grid hairlines blink in, and 312 square pixels sampled from Axiara's real
 * emblem gather along spiral arcs into the crisp 5-petal mark.
 */
export const Scene01PixelMark: React.FC = () => {
  const frame = useCurrentFrame();

  // Subtle camera breathe-out as pixels gather so the lock-in feels sculptural
  const camScale = lerp(1.16, 1.0, prog(frame, 0, 74, EASE.outExpo));
  // Faint architectural guide grid fades up briefly then clears as mark locks
  const gridOpacity =
    prog(frame, 4, 20, EASE.outQuint) *
    (1 - prog(frame, 58, 78, EASE.inOutCubic));

  // Initial pulse ring around the single seed dot (frames 0..22)
  const seedRing = prog(frame, 2, 26, EASE.outExpo);
  // Subtle lock-in scale settle to match Scene 02 opening emblem (280px)
  const solidFade = prog(frame, 62, 79, EASE.inOutCubic);
  const logoSize = lerp(310, 220, prog(frame, 64, 81, EASE.inOutQuart));

  return (
    <AbsoluteFill
      style={{
        backgroundColor: COLORS.bg,
        alignItems: "center",
        justifyContent: "center",
        overflow: "hidden",
      }}
    >
      {/* Warm minimal studio glow */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          background:
            "radial-gradient(circle at 50% 50%, rgba(255,255,255,0.72) 0%, rgba(247,243,242,0) 62%)",
        }}
      />

      {/* Precision calibration grid & crosshair */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: gridOpacity * 0.55,
          backgroundImage:
            "linear-gradient(to right, rgba(40,17,16,0.06) 1px, transparent 1px), linear-gradient(to bottom, rgba(40,17,16,0.06) 1px, transparent 1px)",
          backgroundSize: "48px 48px",
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 480,
          height: 1,
          backgroundColor: "rgba(176,62,71,0.22)",
          opacity: gridOpacity,
          transform: `scaleX(${prog(frame, 2, 24, EASE.outExpo)})`,
        }}
      />
      <div
        style={{
          position: "absolute",
          width: 1,
          height: 480,
          backgroundColor: "rgba(176,62,71,0.22)",
          opacity: gridOpacity,
          transform: `scaleY(${prog(frame, 2, 24, EASE.outExpo)})`,
        }}
      />

      {/* Expanding scale-setting pulse ring around the opening dot */}
      {seedRing > 0 && seedRing < 0.99 && (
        <div
          style={{
            position: "absolute",
            width: 340,
            height: 340,
            borderRadius: "50%",
            border: `1.5px solid rgba(176,62,71,${((1 - seedRing) * 0.45).toFixed(3)})`,
            transform: `scale(${lerp(0.06, 1.0, seedRing)})`,
          }}
        />
      )}

      {/* Pixel-assembled Axiara 5-petal emblem */}
      <div
        style={{
          transform: `scale(${camScale})`,
          display: "flex",
          alignItems: "center",
          justifyContent: "center",
        }}
      >
        <PixelLogo
          size={logoSize}
          frame={frame}
          startFrame={2}
          gatherDuration={56}
          gapRatio={0.14}
          solidFade={solidFade}
          showGuideDot
        />
      </div>
    </AbsoluteFill>
  );
};
