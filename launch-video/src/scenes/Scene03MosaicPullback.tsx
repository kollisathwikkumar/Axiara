import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import {
  CheckCircle2,
  Database,
  FileCode2,
  Lock,
  ShieldCheck,
  Sigma,
  Sparkles,
  XCircle,
} from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import {
  BrandLogo,
  CanvasDotGrid,
  MeadowBackground,
  SteppedHorizonGradient,
} from "../components/Primitives";
import { AxiaraGradientLockup } from "./Scene02GradientReveal";

interface MosaicCardDef {
  id: string;
  x: number; // px relative to 1920x1080 center
  y: number;
  w: number;
  h: number;
  delay: number;
  parallax: number;
  title: string;
  dark?: boolean;
  render: () => React.ReactNode;
}

const WindowFrame: React.FC<{
  title: string;
  badge?: string;
  badgeColor?: string;
  badgeBg?: string;
  children: React.ReactNode;
  dark?: boolean;
}> = ({ title, badge, badgeColor, badgeBg, children, dark }) => (
  <div
    style={{
      width: "100%",
      height: "100%",
      borderRadius: 20,
      backgroundColor: dark ? "#240e0e" : "#fcf9f9",
      border: dark
        ? "1px solid rgba(255,244,242,0.18)"
        : "1px solid rgba(40,17,16,0.10)",
      boxShadow:
        "0 26px 64px rgba(40,17,16,0.12), 0 4px 14px rgba(40,17,16,0.05)",
      overflow: "hidden",
      display: "flex",
      flexDirection: "column",
      fontFamily: FONT_SANS,
    }}
  >
    <div
      style={{
        height: 36,
        padding: "0 14px",
        display: "flex",
        alignItems: "center",
        justifyContent: "space-between",
        borderBottom: dark
          ? "1px solid rgba(255,244,242,0.12)"
          : `1px solid ${COLORS.line}`,
        backgroundColor: dark ? "rgba(255,255,255,0.03)" : "#f9f5f4",
        flexShrink: 0,
      }}
    >
      <div style={{ display: "flex", alignItems: "center", gap: 6 }}>
        {["#d9b7b4", "#e2cbc6", "#c8cfc9"].map((dot) => (
          <span
            key={dot}
            style={{
              width: 8,
              height: 8,
              borderRadius: "50%",
              backgroundColor: dark ? "rgba(255,244,242,0.22)" : dot,
            }}
          />
        ))}
        <span
          style={{
            marginLeft: 8,
            fontSize: 11.5,
            fontWeight: 500,
            color: dark ? "rgba(248,237,237,0.72)" : COLORS.inkMuted,
          }}
        >
          {title}
        </span>
      </div>
      {badge && (
        <span
          style={{
            fontFamily: FONT_MONO,
            fontSize: 9.5,
            fontWeight: 600,
            color: badgeColor ?? COLORS.proved,
            backgroundColor: badgeBg ?? COLORS.provedBg,
            padding: "2px 8px",
            borderRadius: 999,
          }}
        >
          {badge}
        </span>
      )}
    </div>
    <div style={{ flex: 1, position: "relative", overflow: "hidden" }}>
      {children}
    </div>
  </div>
);

const MOSAIC_CARDS: MosaicCardDef[] = [
  {
    id: "ask-meadow",
    x: -560,
    y: -270,
    w: 440,
    h: 270,
    delay: 6,
    parallax: 1.0,
    title: "Ask Workspace",
    render: () => (
      <div style={{ position: "relative", width: "100%", height: "100%" }}>
        <MeadowBackground darkBottom={0.5} />
        <div
          style={{
            position: "absolute",
            inset: 0,
            display: "flex",
            flexDirection: "column",
            alignItems: "center",
            justifyContent: "center",
            padding: 20,
            gap: 12,
          }}
        >
          <div
            style={{
              fontSize: 18,
              fontWeight: 600,
              color: COLORS.ink,
              letterSpacing: "-0.02em",
            }}
          >
            What would you like to verify?
          </div>
          <div
            style={{
              width: "88%",
              height: 62,
              borderRadius: 16,
              background: "rgba(40,17,16,0.70)",
              border: "1px solid rgba(255,244,242,0.34)",
              padding: "10px 14px",
              display: "flex",
              alignItems: "flex-end",
              justifyContent: "space-between",
            }}
          >
            <span style={{ fontSize: 11, color: "rgba(255,244,242,0.68)" }}>
              Verify (x²−a²)/(x−a) = b...
            </span>
            <span
              style={{
                width: 22,
                height: 22,
                borderRadius: "50%",
                background: COLORS.accent,
                display: "inline-flex",
                alignItems: "center",
                justifyContent: "center",
                color: "#fff",
                fontSize: 11,
                fontWeight: 700,
              }}
            >
              ↑
            </span>
          </div>
        </div>
      </div>
    ),
  },
  {
    id: "z3-obligations",
    x: 0,
    y: -305,
    w: 500,
    h: 225,
    delay: 8,
    parallax: 0.72,
    title: "Axiara Verify · Algebra",
    render: () => (
      <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
        <div
          style={{
            display: "flex",
            alignItems: "center",
            justifyContent: "space-between",
            fontFamily: FONT_MONO,
            fontSize: 11.5,
            color: COLORS.ink,
            fontWeight: 600,
          }}
        >
          <span style={{ display: "inline-flex", gap: 6, alignItems: "center" }}>
            <Sigma size={14} color={COLORS.accent} /> Z3 + SymPy Obligations
          </span>
          <span style={{ color: COLORS.proved }}>4/4 UNSAT</span>
        </div>
        {[
          ["guard_coverage", "14 ms", "PROVED_SCOPED"],
          ["branch_expr_defined", "8 ms", "PROVED_SCOPED"],
          ["lost_solution", "21 ms", "PROVED_SCOPED"],
          ["spurious_solution", "19 ms", "PROVED_SCOPED"],
        ].map(([name, ms, st]) => (
          <div
            key={name}
            style={{
              display: "flex",
              justifyContent: "space-between",
              padding: "6px 10px",
              borderRadius: 8,
              backgroundColor: COLORS.bg,
              fontFamily: FONT_MONO,
              fontSize: 10.5,
            }}
          >
            <span style={{ color: COLORS.ink }}>{name}</span>
            <span style={{ display: "flex", gap: 10 }}>
              <span style={{ color: COLORS.inkMuted }}>{ms}</span>
              <span style={{ color: COLORS.proved, fontWeight: 600 }}>{st}</span>
            </span>
          </div>
        ))}
      </div>
    ),
  },
  {
    id: "shield-policy",
    x: 560,
    y: -275,
    w: 440,
    h: 265,
    delay: 10,
    parallax: 1.08,
    title: "Axiara Shield · Policy v4",
    render: () => (
      <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 12 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
          <ShieldCheck size={18} color={COLORS.accent} />
          <span style={{ fontSize: 15, fontWeight: 600, color: COLORS.ink }}>
            Default-Deny Egress
          </span>
        </div>
        {[
          ["External inference", "LOCAL_ONLY", COLORS.proved],
          ["Secret / PII detector", "0 hits", COLORS.ink],
          ["NFKC zero-width norm", "ACTIVE", COLORS.proved],
          ["Aliased SQL schema", "col_0, col_1…", COLORS.inkSecondary],
        ].map(([k, v, c]) => (
          <div
            key={k}
            style={{
              display: "flex",
              justifyContent: "space-between",
              alignItems: "center",
              paddingBottom: 8,
              borderBottom: `1px solid ${COLORS.line}`,
              fontSize: 12,
            }}
          >
            <span style={{ color: COLORS.inkSecondary }}>{k}</span>
            <span style={{ fontFamily: FONT_MONO, fontSize: 11, fontWeight: 600, color: c }}>
              {v}
            </span>
          </div>
        ))}
      </div>
    ),
  },
  {
    id: "counterexample",
    x: -595,
    y: 45,
    w: 420,
    h: 260,
    delay: 9,
    parallax: 0.9,
    title: "Witness Re-check",
    render: () => (
      <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 12 }}>
        <div
          style={{
            display: "inline-flex",
            alignItems: "center",
            gap: 6,
            padding: "4px 10px",
            borderRadius: 999,
            backgroundColor: COLORS.disprovedBg,
            border: `1px solid ${COLORS.disprovedBorder}`,
            color: COLORS.disproved,
            fontFamily: FONT_MONO,
            fontSize: 11,
            fontWeight: 600,
            alignSelf: "flex-start",
          }}
        >
          <XCircle size={13} /> DISPROVED
        </div>
        <div
          style={{
            fontFamily: FONT_MONO,
            fontSize: 12.5,
            color: COLORS.ink,
            padding: "10px 12px",
            borderRadius: 10,
            backgroundColor: COLORS.bg,
          }}
        >
          (x² − a²) / (x − a) = b
        </div>
        <p style={{ fontSize: 12.5, color: COLORS.inkSecondary, lineHeight: 1.5, margin: 0 }}>
          Spurious root at <strong style={{ color: COLORS.disproved }}>a = 1, b = 2 → x = 1</strong>.
          Denominator <span style={{ fontFamily: FONT_MONO }}>(x − a) = 0</span>.
        </p>
        <div style={{ fontFamily: FONT_MONO, fontSize: 10.5, color: COLORS.proved }}>
          ✓ Fraction exact recheck confirmed
        </div>
      </div>
    ),
  },
  {
    id: "sql-snapshot",
    x: 595,
    y: 45,
    w: 420,
    h: 260,
    delay: 12,
    parallax: 0.95,
    title: "GHCN Snapshot · DuckDB",
    render: () => (
      <div style={{ padding: 18, display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span style={{ display: "inline-flex", alignItems: "center", gap: 6, fontSize: 13, fontWeight: 600, color: COLORS.ink }}>
            <Database size={14} color={COLORS.tested} /> ghcn-sample.csv
          </span>
          <span
            style={{
              fontFamily: FONT_MONO,
              fontSize: 10,
              color: COLORS.tested,
              backgroundColor: COLORS.testedBg,
              padding: "2px 7px",
              borderRadius: 999,
            }}
          >
            TESTED_SNAPSHOT
          </span>
        </div>
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr 0.7fr",
            fontFamily: FONT_MONO,
            fontSize: 10,
            rowGap: 6,
            columnGap: 8,
            color: COLORS.inkSecondary,
            padding: 10,
            borderRadius: 10,
            backgroundColor: COLORS.bg,
          }}
        >
          <strong style={{ color: COLORS.inkMuted }}>station</strong>
          <strong style={{ color: COLORS.inkMuted }}>date</strong>
          <strong style={{ color: COLORS.inkMuted }}>tmax</strong>
          <span>USW00001</span><span>2024-07-15</span><span>325</span>
          <span>USW00002</span><span>2024-07-15</span><span>290</span>
          <span>USW00003</span><span>2024-07-15</span><span style={{ color: COLORS.inkMuted }}>NULL</span>
          <span>USW00004</span><span>2024-07-15</span><span style={{ color: COLORS.disproved }}>490 (X)</span>
        </div>
        <div style={{ fontFamily: FONT_MONO, fontSize: 10, color: COLORS.inkMuted }}>
          sha256: 7d3a91c4…e209 · Oracle matched
        </div>
      </div>
    ),
  },
  {
    id: "lineage-dag",
    x: -510,
    y: 335,
    w: 440,
    h: 215,
    delay: 14,
    parallax: 1.12,
    title: "Axiara Trace · Lineage DAG",
    render: () => (
      <div style={{ padding: 20, display: "flex", flexDirection: "column", justifyContent: "space-between", height: "100%" }}>
        <div style={{ display: "flex", alignItems: "center", justifyContent: "space-between" }}>
          <span style={{ fontSize: 13.5, fontWeight: 600, color: COLORS.ink }}>
            Source → Snapshot → Claim
          </span>
          <span style={{ fontFamily: FONT_MONO, fontSize: 10, color: COLORS.proved }}>SIGNED</span>
        </div>
        <svg width="100%" height="96" viewBox="0 0 380 96">
          <path d="M 55 48 C 110 48, 120 26, 175 26" stroke={COLORS.accent} strokeWidth="2" fill="none" />
          <path d="M 55 48 C 110 48, 120 70, 175 70" stroke={COLORS.lineStrong} strokeWidth="1.8" fill="none" />
          <path d="M 225 26 C 275 26, 285 48, 330 48" stroke={COLORS.proved} strokeWidth="2" fill="none" />
          <path d="M 225 70 C 275 70, 285 48, 330 48" stroke={COLORS.lineStrong} strokeWidth="1.8" fill="none" />
          {[
            { cx: 50, cy: 48, label: "SRC", fill: COLORS.ink },
            { cx: 200, cy: 26, label: "SNAP", fill: COLORS.accent },
            { cx: 200, cy: 70, label: "POL", fill: COLORS.unknown },
            { cx: 335, cy: 48, label: "CLM", fill: COLORS.proved },
          ].map((n) => (
            <g key={n.label}>
              <circle cx={n.cx} cy={n.cy} r={20} fill={n.fill} />
              <text x={n.cx} y={n.cy + 4} textAnchor="middle" fill="#fff" fontSize="9.5" fontFamily="AxiaraMono" fontWeight="600">
                {n.label}
              </text>
            </g>
          ))}
        </svg>
      </div>
    ),
  },
  {
    id: "hkdf-manifest",
    x: 0,
    y: 335,
    w: 470,
    h: 215,
    delay: 11,
    parallax: 0.78,
    title: "Evidence Manifest · HKDF",
    dark: true,
    render: () => (
      <div style={{ padding: 20, fontFamily: FONT_MONO, fontSize: 11, color: "#f8eded", display: "flex", flexDirection: "column", gap: 8 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 7, color: COLORS.hillWarm, fontWeight: 600 }}>
          <Lock size={13} /> manifest.signed.json
        </div>
        <div style={{ color: "rgba(248,237,237,0.72)", lineHeight: 1.65 }}>
          <div>{`{`}</div>
          <div style={{ paddingLeft: 14 }}>{`"status": "PROVED_SCOPED",`}</div>
          <div style={{ paddingLeft: 14 }}>{`"rls_isolated": true,`}</div>
          <div style={{ paddingLeft: 14 }}>{`"sha256": "9f4c2b80…e2a1",`}</div>
          <div style={{ paddingLeft: 14 }}>{`"hmac": "hkdf-sha256:v2"`}</div>
          <div>{`}`}</div>
        </div>
      </div>
    ),
  },
  {
    id: "typed-contract",
    x: 515,
    y: 335,
    w: 430,
    h: 215,
    delay: 15,
    parallax: 1.05,
    title: "Typed Contract · /new",
    render: () => (
      <div style={{ padding: 20, display: "flex", flexDirection: "column", gap: 10 }}>
        <div style={{ display: "flex", alignItems: "center", gap: 7, fontSize: 13.5, fontWeight: 600, color: COLORS.ink }}>
          <FileCode2 size={15} color={COLORS.accent} /> Guarded Rational Spec
        </div>
        <div style={{ fontFamily: FONT_MONO, fontSize: 11, color: COLORS.inkSecondary, lineHeight: 1.65, background: COLORS.bg, borderRadius: 10, padding: "10px 12px" }}>
          <div><span style={{ color: COLORS.accent }}>guard</span>: b != 2*a → x = b - a</div>
          <div><span style={{ color: COLORS.accent }}>guard</span>: b = 2*a  → none</div>
          <div><span style={{ color: COLORS.proved }}>logic</span>: Kleene 3-valued ℝ</div>
        </div>
        <div style={{ display: "flex", alignItems: "center", gap: 6, fontSize: 11.5, color: COLORS.proved, fontWeight: 500 }}>
          <CheckCircle2 size={13} /> Verified across all real parameters
        </div>
      </div>
    ),
  },
];

/**
 * 00:06.2–00:10.2 (120f) · Window mosaic pullback
 * Frame 0 matches Scene 02 pixel-for-pixel, then pulls smoothly back to reveal
 * the gradient title inside one of many Axiara workspace windows across a canvas.
 */
export const Scene03MosaicPullback: React.FC = () => {
  const frame = useCurrentFrame();

  // Pullback starts immediately with crisp easeOutExpo and keeps gentle drift until exit
  const pull = prog(frame, 0, 56, EASE.inOutQuart);
  const drift = prog(frame, 0, 120, EASE.outQuint);
  const outSplit = prog(frame, 102, 120, EASE.inCubic);

  // Center hero window scales smoothly from 1920x1080 full-bleed -> compact 520x292 tile
  const heroW = lerp(1920, 530, pull);
  const heroH = lerp(1080, 298, pull);
  const heroRadius = lerp(0, 24, pull);
  const innerScale = lerp(1, 0.34, pull);

  // Subtle camera float on whole mosaic after pullback
  const mosaicScale = lerp(1.0, 0.94, drift * 0.55) * lerp(1, 1.08, outSplit);

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <CanvasDotGrid
        opacity={lerp(0, 0.58, pull)}
        offsetX={-frame * 0.35}
        offsetY={-frame * 0.18}
      />

      {/* Surrounding mosaic workspace windows */}
      <AbsoluteFill
        style={{
          alignItems: "center",
          justifyContent: "center",
          transform: `scale(${mosaicScale})`,
        }}
      >
        {MOSAIC_CARDS.map((card) => {
          const appear = prog(frame, card.delay, card.delay + 34, EASE.outExpo);
          // Slight outward drift during pullback, then dramatic parting left/right into Scene 04!
          const sideSign = card.x < 0 ? -1 : card.x > 0 ? 1 : card.y < 0 ? -0.35 : 0.35;
          const distScale = lerp(1.38, 1.0, appear);
          const partX = sideSign * outSplit * 1120;
          const partY = card.x === 0 ? (card.y < 0 ? -1 : 1) * outSplit * 580 : 0;
          const floatY = Math.sin(frame * 0.04 + card.delay) * 4 * card.parallax;

          return (
            <div
              key={card.id}
              style={{
                position: "absolute",
                width: card.w,
                height: card.h,
                transform: `translate(${(card.x * distScale + partX).toFixed(1)}px, ${(card.y * distScale + partY + floatY).toFixed(1)}px) scale(${lerp(0.86, 1, appear).toFixed(3)})`,
                opacity: appear * (1 - outSplit * 0.92),
              }}
            >
              <WindowFrame title={card.title} dark={card.dark}>
                {card.render()}
              </WindowFrame>
            </div>
          );
        })}

        {/* Hero gradient title card — exact match to Scene 02 at frame 0 */}
        <div
          style={{
            position: "absolute",
            width: heroW,
            height: heroH,
            borderRadius: heroRadius,
            overflow: "hidden",
            boxShadow:
              pull > 0.02
                ? `0 ${lerp(0, 34, pull)}px ${lerp(0, 90, pull)}px rgba(40,17,16,${lerp(0, 0.28, pull)})`
                : "none",
            border:
              pull > 0.05
                ? "1px solid rgba(255,255,255,0.45)"
                : "none",
            opacity: 1 - outSplit * 0.96,
            transform: `scale(${lerp(1, 0.88, outSplit)})`,
          }}
        >
          <SteppedHorizonGradient
            progress={1}
            merge={1}
            borderRadius={heroRadius}
          />
          <div
            style={{
              position: "absolute",
              inset: 0,
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              transform: `scale(${innerScale}) translateY(-8px)`,
            }}
          >
            <AxiaraGradientLockup
              logoShiftX={0}
              logoScale={1}
              wordmarkReveal={1}
              taglineOpacity={1}
              taglineY={0}
              invertLogo={1}
            />
          </div>
        </div>
      </AbsoluteFill>

      {/* Subtle corner product caption during settled pullback */}
      <div
        style={{
          position: "absolute",
          bottom: 40,
          left: "50%",
          transform: `translateX(-50%) translateY(${lerp(16, 0, prog(frame, 48, 72, EASE.outQuint))}px)`,
          opacity:
            prog(frame, 48, 70, EASE.outQuint) *
            (1 - prog(frame, 96, 112, EASE.inCubic)),
          display: "inline-flex",
          alignItems: "center",
          gap: 10,
          padding: "9px 18px",
          borderRadius: 999,
          backgroundColor: "rgba(252,249,249,0.88)",
          border: `1px solid ${COLORS.line}`,
          boxShadow: "0 10px 28px rgba(40,17,16,0.08)",
          fontFamily: FONT_SANS,
          fontSize: 15,
          fontWeight: 500,
          color: COLORS.ink,
        }}
      >
        <BrandLogo size={18} />
        <span>One verification workspace — four isolated engines</span>
        <Sparkles size={14} color={COLORS.accent} />
      </div>
    </AbsoluteFill>
  );
};
