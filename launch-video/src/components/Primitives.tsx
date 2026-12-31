import React from "react";
import { Img, staticFile, interpolate } from "remotion";
import { COLORS, HORIZON_BANDS, FONT_SANS, EASE, prog, lerp } from "../theme";
import { LOGO_GRID, LOGO_PIXELS } from "../logoPixels";

export const BrandLogo: React.FC<{
  size: number;
  style?: React.CSSProperties;
}> = ({ size, style }) => (
  <Img
    src={staticFile("axiara-logo.png")}
    style={{
      width: size,
      height: size,
      objectFit: "contain",
      display: "block",
      flexShrink: 0,
      ...style,
    }}
  />
);

/**
 * Meadow backdrop using <Img> (never CSS background-image) with Axiara's subtle gradient overlay.
 */
export const MeadowBackground: React.FC<{
  image?: "axiara-ask-bg.jpg" | "axiara-hero.jpg";
  scale?: number;
  blur?: number;
  darkBottom?: number;
  opacity?: number;
}> = ({
  image = "axiara-ask-bg.jpg",
  scale = 1,
  blur = 0,
  darkBottom = 0.56,
  opacity = 1,
}) => (
  <div
    style={{
      position: "absolute",
      inset: 0,
      overflow: "hidden",
      opacity,
      backgroundColor: COLORS.bg,
    }}
  >
    <Img
      src={staticFile(image)}
      style={{
        width: "100%",
        height: "100%",
        objectFit: "cover",
        transform: `scale(${scale})`,
        filter: blur > 0 ? `blur(${blur}px)` : undefined,
      }}
    />
    <div
      style={{
        position: "absolute",
        inset: 0,
        background: `linear-gradient(180deg, rgba(247,243,242,0.06) 0%, transparent 46%, rgba(32,12,13,${(
          darkBottom * 0.36
        ).toFixed(2)}) 72%, rgba(32,12,13,${darkBottom.toFixed(2)}) 100%)`,
      }}
    />
  </div>
);

/**
 * Subtle warm dot-grid canvas backdrop used in mosaic & diagram scenes.
 */
export const CanvasDotGrid: React.FC<{
  opacity?: number;
  spacing?: number;
  offsetX?: number;
  offsetY?: number;
}> = ({ opacity = 0.48, spacing = 36, offsetX = 0, offsetY = 0 }) => (
  <div
    style={{
      position: "absolute",
      inset: 0,
      backgroundColor: COLORS.bg,
      overflow: "hidden",
    }}
  >
    {/* Subtle warm ambient radial washes */}
    <div
      style={{
        position: "absolute",
        inset: 0,
        background:
          "radial-gradient(ellipse 68% 58% at 22% 18%, rgba(226,161,135,0.22), transparent 65%), radial-gradient(ellipse 60% 52% at 84% 78%, rgba(176,62,71,0.12), transparent 65%), radial-gradient(ellipse 50% 44% at 62% 18%, rgba(184,192,197,0.24), transparent 62%)",
      }}
    />
    <div
      style={{
        position: "absolute",
        inset: -spacing * 2,
        opacity,
        backgroundImage: `radial-gradient(circle, rgba(94,56,57,0.24) 1.35px, transparent 1.45px)`,
        backgroundSize: `${spacing}px ${spacing}px`,
        transform: `translate(${offsetX % spacing}px, ${offsetY % spacing}px)`,
      }}
    />
  </div>
);

/**
 * Stepped color wipe that rises in staggered horizontal strata and melts into a smooth horizon gradient.
 * Shared across Scene 02, Scene 03 (center window), and Scene 13 (closing return).
 */
export const SteppedHorizonGradient: React.FC<{
  progress: number; // 0 = hidden below, 1 = fully risen stepped strata
  merge: number; // 0 = crisp stepped bands, 1 = melted continuous gradient
  borderRadius?: number;
}> = ({ progress, merge, borderRadius = 0 }) => {
  const numBands = HORIZON_BANDS.length;
  return (
    <div
      style={{
        position: "absolute",
        inset: 0,
        overflow: "hidden",
        borderRadius,
        pointerEvents: "none",
      }}
    >
      {/* Crisp stepped strata rising sequentially from bottom */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: 1 - merge,
        }}
      >
        {HORIZON_BANDS.map((color, idx) => {
          // Each band rises slightly delayed; deeper oxblood bands settle lower, ivory sits high
          const bandStart = idx * 0.095;
          const bandEnd = bandStart + 0.52;
          const t = interpolate(progress, [bandStart, bandEnd], [0, 1], {
            extrapolateLeft: "clamp",
            extrapolateRight: "clamp",
            easing: EASE.outExpo,
          });
          // Target vertical top % creates dramatic stepped strata from top to bottom
          const targetTopPct = (idx / numBands) * 100 - 4;
          const yPct = lerp(108, targetTopPct, t);
          return (
            <div
              key={color}
              style={{
                position: "absolute",
                left: 0,
                right: 0,
                top: `${yPct}%`,
                height: `${100 / numBands + 22}%`,
                backgroundColor: color,
                boxShadow:
                  idx > 0 ? "0 -10px 28px rgba(32,12,13,0.18)" : undefined,
              }}
            />
          );
        })}
      </div>

      {/* Seamless blended painterly gradient fading over the steps */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: merge,
          background:
            "radial-gradient(ellipse 92% 70% at 18% 8%, #f6e7e2 0%, rgba(242,221,215,0.2) 52%, transparent 78%), radial-gradient(ellipse 84% 72% at 86% 24%, #e5aa91 0%, rgba(226,161,135,0.18) 56%, transparent 80%), linear-gradient(178deg, #f2ddd7 0%, #e4a990 22%, #c24f58 46%, #8b3236 68%, #4a1d1d 86%, #200c0d 100%)",
        }}
      />

      {/* Subtle warm top sheen */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: merge * 0.42,
          background:
            "radial-gradient(circle at 50% 42%, rgba(255,246,242,0.28) 0%, transparent 56%)",
        }}
      />
    </div>
  );
};

/**
 * Optical Liquid Glass — light surface matching Axiara globals.css
 */
export const GlassCardLight: React.FC<{
  children: React.ReactNode;
  style?: React.CSSProperties;
  radius?: number;
}> = ({ children, style, radius = 26 }) => (
  <div
    style={{
      position: "relative",
      background:
        "linear-gradient(145deg, rgba(255,252,251,0.86) 0%, rgba(250,244,242,0.72) 54%, rgba(255,250,249,0.82) 100%)",
      backdropFilter: "blur(26px) saturate(165%)",
      WebkitBackdropFilter: "blur(26px) saturate(165%)",
      border: "1px solid rgba(255,255,255,0.82)",
      borderRadius: radius,
      boxShadow:
        "inset 0 1.5px 0 rgba(255,255,255,0.95), inset 1px 0 0 rgba(255,255,255,0.55), inset 0 -1px 0 rgba(40,17,16,0.08), 0 28px 68px rgba(28,10,11,0.16), 0 6px 18px rgba(28,10,11,0.07)",
      overflow: "hidden",
      fontFamily: FONT_SANS,
      ...style,
    }}
  >
    <div
      style={{
        position: "absolute",
        left: 28,
        right: 28,
        top: 0,
        height: 1,
        background:
          "linear-gradient(90deg, transparent, rgba(255,255,255,0.95), transparent)",
        pointerEvents: "none",
      }}
    />
    {children}
  </div>
);

/**
 * Optical Liquid Glass — dark oxblood surface matching Axiara globals.css
 */
export const GlassCardDark: React.FC<{
  children: React.ReactNode;
  style?: React.CSSProperties;
  radius?: number;
}> = ({ children, style, radius = 26 }) => (
  <div
    style={{
      position: "relative",
      background:
        "linear-gradient(152deg, rgba(56,21,21,0.78) 0%, rgba(34,12,12,0.76) 55%, rgba(60,24,23,0.80) 100%)",
      backdropFilter: "blur(28px) saturate(185%)",
      WebkitBackdropFilter: "blur(28px) saturate(185%)",
      border: "1px solid rgba(255,244,242,0.30)",
      borderRadius: radius,
      boxShadow:
        "inset 0 1.5px 0 rgba(255,248,246,0.44), inset 1px 0 0 rgba(255,248,246,0.20), inset 0 -1px 0 rgba(255,240,238,0.10), 0 26px 72px rgba(18,5,6,0.40), 0 6px 16px rgba(18,5,6,0.22)",
      overflow: "hidden",
      fontFamily: FONT_SANS,
      ...style,
    }}
  >
    <div
      style={{
        position: "absolute",
        left: 24,
        right: 24,
        top: 0,
        height: 1,
        background:
          "linear-gradient(90deg, transparent, rgba(255,247,245,0.62), transparent)",
        pointerEvents: "none",
      }}
    />
    {children}
  </div>
);

export const GlassPill: React.FC<{
  children: React.ReactNode;
  style?: React.CSSProperties;
}> = ({ children, style }) => (
  <div
    style={{
      display: "inline-flex",
      alignItems: "center",
      gap: 8,
      height: 44,
      padding: "0 18px",
      borderRadius: 999,
      background:
        "linear-gradient(150deg, rgba(255,252,251,0.78) 0%, rgba(249,243,241,0.60) 100%)",
      backdropFilter: "blur(20px) saturate(165%)",
      WebkitBackdropFilter: "blur(20px) saturate(165%)",
      border: "1px solid rgba(255,255,255,0.76)",
      boxShadow:
        "inset 0 1px 0 rgba(255,255,255,0.92), 0 8px 24px rgba(32,12,13,0.12)",
      fontFamily: FONT_SANS,
      fontSize: 15,
      fontWeight: 500,
      color: COLORS.ink,
      whiteSpace: "nowrap",
      ...style,
    }}
  >
    {children}
  </div>
);

/**
 * Pixel-assembly Axiara 5-petal emblem driven by a 0..1 progress value.
 * Used in Scene 01 (assembly from a single dot) and Scene 13 (callback convergence).
 */
export const PixelLogo: React.FC<{
  size: number;
  frame: number;
  startFrame?: number;
  gatherDuration?: number;
  colorOverride?: string;
  gapRatio?: number;
  reverse?: boolean;
  showGuideDot?: boolean;
  solidFade?: number; // 0 = pixels, 1 = crisp PNG overlay
}> = ({
  size,
  frame,
  startFrame = 0,
  gatherDuration = 54,
  colorOverride,
  gapRatio = 0.14,
  solidFade = 0,
  showGuideDot = true,
}) => {
  const cellSize = size / LOGO_GRID;
  const tile = cellSize * (1 - gapRatio);
  const f = frame - startFrame;

  // Single center dot establishes the scale first (frames 0..14)
  const dotAppear = prog(f, -4, 12, EASE.outBack);
  const dotScale = lerp(0, 1, dotAppear);

  return (
    <div
      style={{
        position: "relative",
        width: size,
        height: size,
      }}
    >
      {/* Pixels */}
      <div
        style={{
          position: "absolute",
          inset: 0,
          opacity: 1 - solidFade,
        }}
      >
        {LOGO_PIXELS.map((p, i) => {
          // Outer pixels arrive slightly after inner ring, with deterministic spiral stagger
          const ringDelay = p.d * 30;
          const angleWave = ((p.a + Math.PI) / (2 * Math.PI)) * 6;
          const localStart = 8 + ringDelay + angleWave * 0.45;
          const localEnd = localStart + Math.max(18, gatherDuration * 0.42);
          const t = prog(f, localStart, localEnd, EASE.outExpo);

          const targetX = p.x * cellSize + (cellSize - tile) / 2;
          const targetY = p.y * cellSize + (cellSize - tile) / 2;

          // Deterministic radial drift + subtle swirl from beyond the logo perimeter
          const scatterDist = 140 + ((i * 73) % 240);
          const swirlAngle = p.a + ((i % 2 === 0 ? 1 : -1) * 0.52);
          const originX =
            size / 2 + Math.cos(swirlAngle) * scatterDist - tile / 2;
          const originY =
            size / 2 + Math.sin(swirlAngle) * scatterDist - tile / 2;

          const x = lerp(originX, targetX, t);
          const y = lerp(originY, targetY, t);
          const sc = lerp(0.18, 1, prog(f, localStart, localStart + 14, EASE.outBack));
          const op = prog(f, localStart - 2, localStart + 8, EASE.outQuint);
          const rot = lerp(((i % 5) - 2) * 18, 0, t);
          const radius = lerp(tile * 0.45, tile * 0.18, t);

          return (
            <div
              key={`${p.x}-${p.y}`}
              style={{
                position: "absolute",
                left: 0,
                top: 0,
                width: tile,
                height: tile,
                borderRadius: radius,
                backgroundColor: colorOverride ?? COLORS.accent,
                opacity: op,
                transform: `translate3d(${x.toFixed(2)}px, ${y.toFixed(2)}px, 0) scale(${sc.toFixed(3)}) rotate(${rot.toFixed(2)}deg)`,
                boxShadow:
                  t > 0.92
                    ? "none"
                    : "0 2px 8px rgba(176,62,71,0.18)",
              }}
            />
          );
        })}

        {/* Single seed dot at center setting the grid scale */}
        {showGuideDot && (
          <div
            style={{
              position: "absolute",
              left: size / 2 - tile / 2,
              top: size / 2 - tile / 2,
              width: tile,
              height: tile,
              borderRadius: lerp(tile * 0.5, tile * 0.18, prog(f, 14, 28)),
              backgroundColor: colorOverride ?? COLORS.accent,
              transform: `scale(${dotScale})`,
              opacity: f < 0 ? 0 : 1,
            }}
          />
        )}
      </div>

      {/* Crisp high-res PNG lock-in for razor-sharp close-up / transition */}
      {solidFade > 0.001 && (
        <Img
          src={staticFile("axiara-logo.png")}
          style={{
            position: "absolute",
            inset: 0,
            width: size,
            height: size,
            objectFit: "contain",
            opacity: solidFade,
            filter:
              colorOverride === "#fcf9f9" || colorOverride === "#ffffff"
                ? "brightness(0) invert(1)"
                : undefined,
          }}
        />
      )}
    </div>
  );
};

/**
 * Crisp macOS-style vector pointer with subtle drop shadow, click scale, and ripple ring.
 */
export const VectorCursor: React.FC<{
  x: number;
  y: number;
  clicking?: number; // 0 = idle, 1 = pressed
  ripple?: number; // 0..1 ring expansion
  opacity?: number;
  scale?: number;
}> = ({ x, y, clicking = 0, ripple = 0, opacity = 1, scale = 1 }) => {
  const pressScale = 1 - clicking * 0.16;
  return (
    <div
      style={{
        position: "absolute",
        left: x,
        top: y,
        zIndex: 90,
        pointerEvents: "none",
        opacity,
      }}
    >
      {ripple > 0.001 && ripple < 0.999 && (
        <div
          style={{
            position: "absolute",
            left: -26,
            top: -26,
            width: 52,
            height: 52,
            borderRadius: "50%",
            border: `2.5px solid rgba(176,62,71,${((1 - ripple) * 0.85).toFixed(3)})`,
            backgroundColor: `rgba(176,62,71,${((1 - ripple) * 0.16).toFixed(3)})`,
            transform: `scale(${0.4 + ripple * 1.45})`,
          }}
        />
      )}
      <svg
        width={34}
        height={38}
        viewBox="0 0 28 32"
        style={{
          transformOrigin: "4px 3px",
          transform: `translate(-4px, -3px) scale(${scale * pressScale})`,
          filter: "drop-shadow(0 6px 12px rgba(24,8,8,0.34))",
        }}
      >
        <path
          d="M3.2 2.2L23.4 17.3L14.2 18.6L18.4 27.6L14.3 29.4L10.1 20.4L3.2 26.2V2.2Z"
          fill="#1b0a0a"
          stroke="#ffffff"
          strokeWidth="2.1"
          strokeLinejoin="round"
        />
      </svg>
    </div>
  );
};
