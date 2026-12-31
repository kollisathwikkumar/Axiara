import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import {
  CheckCircle2,
  Database,
  FileText,
  Lock,
  MessageSquare,
  ShieldCheck,
  Sigma,
  XCircle,
} from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, CanvasDotGrid } from "../components/Primitives";

const INPUTS = [
  { label: "Plain-English claim", sub: "POST /v1/ask", icon: MessageSquare },
  { label: "Rational equation", sub: "Restricted AST", icon: Sigma },
  { label: "CSV snapshot", sub: "Pinned SHA-256", icon: Database },
  { label: "Privacy policy", sub: "Shield default-deny", icon: ShieldCheck },
];

const OUTPUTS = [
  {
    label: "PROVED_SCOPED",
    sub: "All 4 obligations UNSAT",
    color: COLORS.proved,
    bg: COLORS.provedBg,
    border: COLORS.provedBorder,
    icon: CheckCircle2,
  },
  {
    label: "Counterexample witness",
    sub: "Exact Fraction re-check",
    color: COLORS.disproved,
    bg: COLORS.disprovedBg,
    border: COLORS.disprovedBorder,
    icon: XCircle,
  },
  {
    label: "HKDF-signed manifest",
    sub: "Byte-integrity lineage",
    color: COLORS.ink,
    bg: COLORS.surface,
    border: COLORS.lineStrong,
    icon: Lock,
  },
  {
    label: "Audit decision record",
    sub: "Payload-free · RLS",
    color: COLORS.tested,
    bg: COLORS.testedBg,
    border: COLORS.testedBorder,
    icon: FileText,
  },
];

/**
 * 00:10.2–00:13.8 (108f) · Split columns
 * The mosaic windows part aside. Inputs and outputs line up on either side of
 * the central Axiara engine hub with animated bezier traces & signal pulses.
 */
export const Scene04SplitColumns: React.FC = () => {
  const frame = useCurrentFrame();

  const hubIn = prog(frame, 4, 28, EASE.outBack);
  const titleIn = prog(frame, 6, 28, EASE.outQuint);
  const outFade = prog(frame, 88, 108, EASE.inOutCubic);

  // Subtle side-panel geometry for bezier curves on 1920x1080
  const centerX = 960;
  const centerY = 548;
  const leftEndX = 590;
  const rightStartX = 1330;
  const rowYs = [330, 476, 622, 768];

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <CanvasDotGrid
        opacity={0.52}
        offsetX={-frame * 0.22}
        offsetY={0}
      />

      {/* Quiet editorial headline above diagram */}
      <div
        style={{
          position: "absolute",
          top: 96,
          left: 0,
          right: 0,
          textAlign: "center",
          fontFamily: FONT_SANS,
          opacity: titleIn * (1 - outFade),
          transform: `translateY(${lerp(18, 0, titleIn)}px)`,
        }}
      >
        <div
          style={{
            fontSize: 13,
            fontFamily: FONT_MONO,
            fontWeight: 600,
            letterSpacing: "0.14em",
            textTransform: "uppercase",
            color: COLORS.accent,
            marginBottom: 10,
          }}
        >
          Reason · Shield · Verify · Trace
        </div>
        <h2
          style={{
            fontSize: 46,
            fontWeight: 600,
            letterSpacing: "-0.032em",
            color: COLORS.ink,
            margin: 0,
          }}
        >
          Models propose. Isolated engines decide.
        </h2>
      </div>

      {/* Animated bezier connectors */}
      <svg
        width={1920}
        height={1080}
        viewBox="0 0 1920 1080"
        style={{
          position: "absolute",
          inset: 0,
          pointerEvents: "none",
          opacity: 1 - outFade,
        }}
      >
        {rowYs.map((y, idx) => {
          const inPath = `M ${leftEndX} ${y} C ${leftEndX + 160} ${y}, ${centerX - 180} ${centerY}, ${centerX - 92} ${centerY}`;
          const outPath = `M ${centerX + 92} ${centerY} C ${centerX + 180} ${centerY}, ${rightStartX - 160} ${y}, ${rightStartX} ${y}`;

          const drawIn = prog(frame, 18 + idx * 6, 48 + idx * 6, EASE.outExpo);
          const drawOut = prog(frame, 42 + idx * 6, 72 + idx * 6, EASE.outExpo);

          // Traveling pulse dash
          const pulseIn = ((frame * 2.4 + idx * 24) % 100) / 100;
          const pulseOut = ((frame * 2.4 + idx * 24 + 45) % 100) / 100;

          return (
            <g key={y}>
              <path
                d={inPath}
                fill="none"
                stroke={COLORS.lineStrong}
                strokeWidth="2"
                pathLength={1}
                strokeDasharray="1"
                strokeDashoffset={1 - drawIn}
              />
              {drawIn > 0.6 && (
                <path
                  d={inPath}
                  fill="none"
                  stroke={COLORS.accent}
                  strokeWidth="3"
                  strokeLinecap="round"
                  pathLength={1}
                  strokeDasharray="0.14 0.86"
                  strokeDashoffset={1 - pulseIn}
                  opacity={0.9}
                />
              )}

              <path
                d={outPath}
                fill="none"
                stroke={COLORS.lineStrong}
                strokeWidth="2"
                pathLength={1}
                strokeDasharray="1"
                strokeDashoffset={1 - drawOut}
              />
              {drawOut > 0.6 && (
                <path
                  d={outPath}
                  fill="none"
                  stroke={OUTPUTS[idx].color}
                  strokeWidth="3"
                  strokeLinecap="round"
                  pathLength={1}
                  strokeDasharray="0.14 0.86"
                  strokeDashoffset={1 - pulseOut}
                  opacity={0.92}
                />
              )}
            </g>
          );
        })}
      </svg>

      {/* Left Column: Inputs */}
      {INPUTS.map((item, idx) => {
        const Icon = item.icon;
        const t = prog(frame, 8 + idx * 7, 34 + idx * 7, EASE.outExpo);
        return (
          <div
            key={item.label}
            style={{
              position: "absolute",
              left: 170,
              top: rowYs[idx] - 46,
              width: 420,
              height: 92,
              borderRadius: 22,
              backgroundColor: "rgba(252,249,249,0.94)",
              border: `1px solid ${COLORS.lineStrong}`,
              boxShadow: "0 14px 36px rgba(40,17,16,0.08)",
              padding: "0 24px",
              display: "flex",
              alignItems: "center",
              gap: 18,
              fontFamily: FONT_SANS,
              opacity: t * (1 - outFade),
              transform: `translateX(${lerp(-90, 0, t) - outFade * 120}px)`,
            }}
          >
            <div
              style={{
                width: 48,
                height: 48,
                borderRadius: 14,
                backgroundColor: COLORS.accentSoft,
                border: `1px solid rgba(176,62,71,0.18)`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                flexShrink: 0,
              }}
            >
              <Icon size={22} color={COLORS.accent} strokeWidth={2} />
            </div>
            <div>
              <div style={{ fontSize: 19, fontWeight: 600, color: COLORS.ink, letterSpacing: "-0.015em" }}>
                {item.label}
              </div>
              <div style={{ fontSize: 13.5, fontFamily: FONT_MONO, color: COLORS.inkMuted, marginTop: 3 }}>
                {item.sub}
              </div>
            </div>
          </div>
        );
      })}

      {/* Center Hub: Axiara Verify Engine */}
      <div
        style={{
          position: "absolute",
          left: centerX - 96,
          top: centerY - 96,
          width: 192,
          height: 192,
          borderRadius: 52,
          backgroundColor: COLORS.ink,
          boxShadow:
            "0 34px 90px rgba(40,17,16,0.34), 0 0 0 12px rgba(176,62,71,0.10), inset 0 1.5px 0 rgba(255,244,242,0.28)",
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          gap: 12,
          transform: `scale(${hubIn * lerp(1, 0.72, outFade)})`,
          opacity: hubIn * (1 - outFade * 0.4),
        }}
      >
        {/* Breathing halo */}
        <div
          style={{
            position: "absolute",
            inset: -24,
            borderRadius: 68,
            border: "1.5px solid rgba(176,62,71,0.28)",
            transform: `scale(${1 + Math.sin(frame * 0.14) * 0.04})`,
          }}
        />
        <BrandLogo
          size={78}
          style={{ filter: "brightness(0) invert(1)" }}
        />
        <span
          style={{
            fontFamily: FONT_MONO,
            fontSize: 11.5,
            fontWeight: 600,
            letterSpacing: "0.08em",
            textTransform: "uppercase",
            color: "rgba(248,237,237,0.82)",
          }}
        >
          Axiara Verify
        </span>
      </div>

      {/* Right Column: Outputs */}
      {OUTPUTS.map((item, idx) => {
        const Icon = item.icon;
        const t = prog(frame, 38 + idx * 7, 64 + idx * 7, EASE.outExpo);
        return (
          <div
            key={item.label}
            style={{
              position: "absolute",
              left: rightStartX,
              top: rowYs[idx] - 46,
              width: 420,
              height: 92,
              borderRadius: 22,
              backgroundColor: item.bg,
              border: `1.5px solid ${item.border}`,
              boxShadow: "0 14px 36px rgba(40,17,16,0.08)",
              padding: "0 24px",
              display: "flex",
              alignItems: "center",
              gap: 18,
              fontFamily: FONT_SANS,
              opacity: t * (1 - outFade),
              transform: `translateX(${lerp(90, 0, t) + outFade * 120}px)`,
            }}
          >
            <div
              style={{
                width: 48,
                height: 48,
                borderRadius: 14,
                backgroundColor: "rgba(255,255,255,0.78)",
                border: `1px solid ${item.border}`,
                display: "flex",
                alignItems: "center",
                justifyContent: "center",
                flexShrink: 0,
              }}
            >
              <Icon size={22} color={item.color} strokeWidth={2} />
            </div>
            <div>
              <div
                style={{
                  fontSize: 18.5,
                  fontWeight: 600,
                  color: item.color,
                  letterSpacing: "-0.015em",
                }}
              >
                {item.label}
              </div>
              <div style={{ fontSize: 13.5, fontFamily: FONT_MONO, color: COLORS.inkMuted, marginTop: 3 }}>
                {item.sub}
              </div>
            </div>
          </div>
        );
      })}

      {/* Column footers */}
      <div
        style={{
          position: "absolute",
          top: 842,
          left: 170,
          width: 420,
          textAlign: "center",
          fontFamily: FONT_MONO,
          fontSize: 12,
          color: COLORS.inkMuted,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          opacity: prog(frame, 28, 48) * (1 - outFade),
        }}
      >
        Inputs · Untrusted &amp; Ambiguous
      </div>
      <div
        style={{
          position: "absolute",
          top: 842,
          left: rightStartX,
          width: 420,
          textAlign: "center",
          fontFamily: FONT_MONO,
          fontSize: 12,
          color: COLORS.inkMuted,
          letterSpacing: "0.08em",
          textTransform: "uppercase",
          opacity: prog(frame, 52, 72) * (1 - outFade),
        }}
      >
        Outputs · Bounded &amp; Reproducible
      </div>
    </AbsoluteFill>
  );
};
