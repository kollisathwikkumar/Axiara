import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Database, ShieldCheck, Sigma } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { GlassCardLight, MeadowBackground } from "../components/Primitives";
import { AxiaraComposer, type ComposerAttachment } from "../components/AxiaraComposer";
import { AskHeader } from "./Scene05BadgeToApp";

interface RefCardSpec {
  id: string;
  name: string;
  meta: string;
  badge: string;
  accent: string;
  accentBg: string;
  icon: React.ReactNode;
  startX: number; // px offset from center
  startY: number;
  startRot: number;
  targetX: number; // docked position in composer attachment strip
  targetY: number;
  flyInStart: number;
  collapseStart: number;
  body: React.ReactNode;
}

/**
 * 00:23.1–00:28.6 (165f) · Cards collapse to attachments
 * Three evidence reference cards fan smoothly in above the /ask meadow composer,
 * hold briefly, then arc inward and shrink into crisp attachment pills docked
 * along the top edge of the frosted oxblood composer.
 */
export const Scene07AttachCards: React.FC = () => {
  const frame = useCurrentFrame();

  const cards: RefCardSpec[] = [
    {
      id: "eq",
      name: "claim_rational.tex",
      meta: "AST",
      badge: "Algebra claim",
      accent: COLORS.accent,
      accentBg: COLORS.accentSoft,
      icon: <Sigma size={15} color={COLORS.hillWarm} strokeWidth={2.2} />,
      startX: -410,
      startY: -195,
      startRot: -5.5,
      targetX: -280,
      targetY: 56,
      flyInStart: 4,
      collapseStart: 78,
      body: (
        <div style={{ display: "flex", flexDirection: "column", gap: 10 }}>
          <div
            style={{
              fontFamily: FONT_MONO,
              fontSize: 19,
              fontWeight: 600,
              color: COLORS.ink,
              backgroundColor: COLORS.bg,
              padding: "14px 16px",
              borderRadius: 12,
              textAlign: "center",
            }}
          >
            (x² − a²) / (x − a) = b
          </div>
          <div style={{ fontSize: 13, color: COLORS.inkSecondary, lineHeight: 1.45 }}>
            Proposed answer: <strong style={{ fontFamily: FONT_MONO, color: COLORS.ink }}>x = b − a</strong>
            <br />Domain: real numbers ℝ
          </div>
        </div>
      ),
    },
    {
      id: "csv",
      name: "ghcn-sample.csv",
      meta: "4 rows",
      badge: "Dataset snapshot",
      accent: COLORS.tested,
      accentBg: COLORS.testedBg,
      icon: <Database size={15} color={COLORS.hillWarm} strokeWidth={2.2} />,
      startX: 0,
      startY: -225,
      startRot: 1.2,
      targetX: -30,
      targetY: 56,
      flyInStart: 14,
      collapseStart: 92,
      body: (
        <div
          style={{
            display: "grid",
            gridTemplateColumns: "1fr 1fr 0.7fr",
            rowGap: 6,
            columnGap: 8,
            fontFamily: FONT_MONO,
            fontSize: 11.5,
            color: COLORS.inkSecondary,
            backgroundColor: COLORS.bg,
            borderRadius: 12,
            padding: 12,
          }}
        >
          <strong style={{ color: COLORS.inkMuted }}>station</strong>
          <strong style={{ color: COLORS.inkMuted }}>date</strong>
          <strong style={{ color: COLORS.inkMuted }}>value</strong>
          <span>USW00001</span><span>2024-07-15</span><span>325</span>
          <span>USW00002</span><span>2024-07-15</span><span>290</span>
          <span>USW00003</span><span>2024-07-15</span><span style={{ color: COLORS.inkMuted }}>NULL</span>
          <span>USW00004</span><span>2024-07-15</span><span style={{ color: COLORS.disproved }}>490 (X)</span>
        </div>
      ),
    },
    {
      id: "pol",
      name: "policy_local.json",
      meta: "v4",
      badge: "Shield policy",
      accent: COLORS.proved,
      accentBg: COLORS.provedBg,
      icon: <ShieldCheck size={15} color={COLORS.hillWarm} strokeWidth={2.2} />,
      startX: 410,
      startY: -195,
      startRot: 5.5,
      targetX: 215,
      targetY: 56,
      flyInStart: 24,
      collapseStart: 106,
      body: (
        <div style={{ fontFamily: FONT_MONO, fontSize: 12, lineHeight: 1.7, color: COLORS.inkSecondary, backgroundColor: COLORS.bg, borderRadius: 12, padding: 12 }}>
          <div><span style={{ color: COLORS.proved }}>mode:</span> LOCAL_ONLY</div>
          <div><span style={{ color: COLORS.proved }}>egress:</span> false</div>
          <div><span style={{ color: COLORS.proved }}>pii_filter:</span> NFKC + strict</div>
          <div><span style={{ color: COLORS.proved }}>retention:</span> 365 days</div>
        </div>
      ),
    },
  ];

  const dockedAttachments: ComposerAttachment[] = cards.map((c) => {
    const land = prog(frame, c.collapseStart + 18, c.collapseStart + 32, EASE.outBack);
    return {
      name: c.name,
      meta: c.meta,
      icon: c.icon,
      opacity: land,
      scale: lerp(0.65, 1, land),
    };
  });

  // Gentle camera focus shift downward toward the composer as cards dock
  const camScale = lerp(1.0, 1.07, prog(frame, 88, 160, EASE.inOutCubic));
  const camY = lerp(0, -18, prog(frame, 88, 160, EASE.inOutCubic));

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <MeadowBackground darkBottom={0.54} scale={lerp(1.0, 1.03, prog(frame, 0, 165))} />
      <AskHeader />

      <div
        style={{
          position: "absolute",
          inset: 0,
          display: "flex",
          flexDirection: "column",
          alignItems: "center",
          justifyContent: "center",
          paddingTop: 120,
          transform: `translateY(${camY}px) scale(${camScale})`,
        }}
      >
        {/* Subtle headline receding as cards collapse */}
        <h1
          style={{
            position: "absolute",
            top: 132,
            fontFamily: FONT_SANS,
            fontSize: 44,
            fontWeight: 600,
            letterSpacing: "-0.032em",
            color: COLORS.ink,
            opacity: prog(frame, 0, 20, EASE.outQuint) * (1 - prog(frame, 82, 118, EASE.inCubic)),
            transform: `translateY(${lerp(12, 0, prog(frame, 0, 20))}px)`,
          }}
        >
          Drop context straight into Ask.
        </h1>

        {/* Anchored frosted composer */}
        <div style={{ marginTop: 120, position: "relative", zIndex: 10 }}>
          <AxiaraComposer
            width={920}
            attachments={dockedAttachments.filter((a) => (a.opacity ?? 0) > 0.01)}
            minBodyHeight={96}
          />
        </div>

        {/* Floating cards flying in, hovering, then collapsing into composer strip */}
        {cards.map((c) => {
          const flyIn = prog(frame, c.flyInStart, c.flyInStart + 26, EASE.outBack);
          const collapse = prog(frame, c.collapseStart, c.collapseStart + 24, EASE.inOutQuart);

          // Arc upward slightly on collapse for organic motion
          const arcLift = Math.sin(collapse * Math.PI) * -58;
          const x = lerp(c.startX, c.targetX, collapse);
          const y =
            lerp(c.startY - 120, c.startY, flyIn) +
            lerp(0, c.targetY - c.startY, collapse) +
            arcLift +
            Math.sin(frame * 0.05 + c.flyInStart) * 5 * (1 - collapse);
          const rot = lerp(c.startRot, 0, collapse);
          const sc = lerp(0.84, 1.0, flyIn) * lerp(1.0, 0.24, collapse);
          const op =
            prog(frame, c.flyInStart, c.flyInStart + 12, EASE.outQuint) *
            (1 - prog(frame, c.collapseStart + 17, c.collapseStart + 25, EASE.inCubic));

          if (op <= 0.005) return null;

          return (
            <div
              key={c.id}
              style={{
                position: "absolute",
                width: 340,
                transform: `translate(${x}px, ${y}px) rotate(${rot}deg) scale(${sc})`,
                opacity: op,
                zIndex: 20,
                pointerEvents: "none",
              }}
            >
              <GlassCardLight radius={22} style={{ padding: 20 }}>
                <div
                  style={{
                    display: "flex",
                    alignItems: "center",
                    justifyContent: "space-between",
                    marginBottom: 14,
                  }}
                >
                  <span
                    style={{
                      fontFamily: FONT_MONO,
                      fontSize: 12.5,
                      fontWeight: 600,
                      color: COLORS.ink,
                    }}
                  >
                    {c.name}
                  </span>
                  <span
                    style={{
                      fontSize: 11,
                      fontWeight: 600,
                      color: c.accent,
                      backgroundColor: c.accentBg,
                      padding: "3px 9px",
                      borderRadius: 999,
                    }}
                  >
                    {c.badge}
                  </span>
                </div>
                {c.body}
              </GlassCardLight>
            </div>
          );
        })}
      </div>
    </AbsoluteFill>
  );
};
