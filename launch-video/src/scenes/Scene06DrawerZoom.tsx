import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Clock, MessageSquare, Plus, Search, Settings, X } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS, EASE, prog, lerp } from "../theme";
import { BrandLogo, MeadowBackground, VectorCursor } from "../components/Primitives";
import { AxiaraComposer } from "../components/AxiaraComposer";
import { AskHeader } from "./Scene05BadgeToApp";

const DRAWER_CHATS = [
  { title: "Quadratic root check", meta: "2 turns · Verified", status: COLORS.proved },
  { title: "Rational domain checks", meta: "3 turns · Issue found", status: COLORS.accent, active: true },
  { title: "GHCN TMAX anomaly SQL", meta: "4 turns · Data checked", status: COLORS.tested },
  { title: "Linear inequality a·x > 1", meta: "1 turn · Verified", status: COLORS.proved },
  { title: "Shield policy v4 review", meta: "2 turns · Local-only", status: COLORS.unknown },
];

/**
 * 00:18.3–00:23.1 (144f) · Cursor guided zoom
 * Pointer glides to the History pill, opens the frosted WorkspaceDrawer, camera
 * follows down to "Rational domain checks", row brightens on hover/click, and
 * workspace opens cleanly into the active check composer.
 */
export const Scene06DrawerZoom: React.FC = () => {
  const frame = useCurrentFrame();

  // Cursor travels: center -> History pill (top-right, ~1600,44) -> click -> drawer row (~260,445) -> click
  const moveToHistory = prog(frame, 4, 34, EASE.inOutCubic);
  const clickHistory = prog(frame, 36, 41, EASE.sharp) * (1 - prog(frame, 41, 47, EASE.sharp));
  const rippleHistory = prog(frame, 36, 56, EASE.outExpo);

  const drawerSlide = prog(frame, 42, 70, EASE.outExpo);
  const drawerClose = prog(frame, 114, 138, EASE.inOutQuart);
  const drawerX = lerp(-500, 18, drawerSlide) + lerp(0, -520, drawerClose);

  // Camera zoom softly tracks the cursor into the drawer while keeping left edge cleanly framed
  const camZoomIn = prog(frame, 48, 92, EASE.inOutQuart);
  const camZoomOut = prog(frame, 110, 140, EASE.inOutQuart);
  const camScale = lerp(1.0, 1.24, camZoomIn) - lerp(0, 0.24, camZoomOut);
  const camOriginX = lerp(960, 0, camZoomIn - camZoomOut);
  const camOriginY = lerp(540, 380, camZoomIn - camZoomOut);

  const moveToRow = prog(frame, 62, 92, EASE.inOutCubic);
  const rowHover = prog(frame, 86, 102, EASE.outQuint);
  const clickRow = prog(frame, 102, 107, EASE.sharp) * (1 - prog(frame, 107, 113, EASE.sharp));
  const rippleRow = prog(frame, 102, 122, EASE.outExpo);

  const cursorX =
    frame < 62
      ? lerp(1040, 1618, moveToHistory)
      : lerp(1618, 250, moveToRow);
  const cursorY =
    frame < 62
      ? lerp(580, 46, moveToHistory)
      : lerp(46, 372, moveToRow);

  const activeHeaderGlow =
    prog(frame, 28, 38, EASE.outQuint) * (1 - prog(frame, 48, 62, EASE.outQuint));

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <div
        style={{
          position: "absolute",
          inset: 0,
          transformOrigin: `${camOriginX}px ${camOriginY}px`,
          transform: `scale(${camScale})`,
        }}
      >
        <MeadowBackground darkBottom={0.52} />
        <AskHeader historyHighlight={activeHeaderGlow} />

        {/* Main /ask stage */}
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
            }}
          >
            What would you like to verify?
          </h1>
          <AxiaraComposer width={920} minBodyHeight={96} />
        </div>

        {/* Soft scrim when drawer is open */}
        <div
          style={{
            position: "absolute",
            inset: 0,
            backgroundColor: "rgba(32,12,13,0.22)",
            backdropFilter: "blur(3px)",
            opacity: drawerSlide * (1 - drawerClose),
            zIndex: 30,
          }}
        />

        {/* Frosted WorkspaceDrawer matching Axiara's real component */}
        <div
          style={{
            position: "absolute",
            top: 18,
            bottom: 18,
            left: drawerX,
            width: 440,
            borderRadius: 28,
            background:
              "linear-gradient(155deg, rgba(255,252,251,0.92) 0%, rgba(250,244,242,0.86) 100%)",
            backdropFilter: "blur(28px) saturate(165%)",
            WebkitBackdropFilter: "blur(28px) saturate(165%)",
            border: "1px solid rgba(255,255,255,0.85)",
            boxShadow:
              "inset 0 1.5px 0 rgba(255,255,255,0.95), 0 30px 80px rgba(24,8,8,0.26)",
            display: "flex",
            flexDirection: "column",
            overflow: "hidden",
            fontFamily: FONT_SANS,
            zIndex: 40,
          }}
        >
          {/* Drawer header */}
          <div
            style={{
              display: "flex",
              alignItems: "center",
              justifyContent: "space-between",
              padding: "20px 22px",
              borderBottom: `1px solid ${COLORS.line}`,
            }}
          >
            <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
              <BrandLogo size={20} />
              <span style={{ fontSize: 16, fontWeight: 600, color: COLORS.ink }}>
                Axiara
              </span>
            </div>
            <div style={{ display: "flex", alignItems: "center", gap: 8 }}>
              <div
                style={{
                  display: "inline-flex",
                  alignItems: "center",
                  gap: 5,
                  height: 32,
                  padding: "0 12px",
                  borderRadius: 999,
                  backgroundColor: "rgba(255,255,255,0.8)",
                  border: `1px solid ${COLORS.line}`,
                  fontSize: 12.5,
                  fontWeight: 500,
                  color: COLORS.ink,
                }}
              >
                <Plus size={14} /> New chat
              </div>
              <X size={18} color={COLORS.inkMuted} />
            </div>
          </div>

          {/* Tabs */}
          <div
            style={{
              display: "flex",
              gap: 24,
              padding: "0 22px",
              borderBottom: `1px solid ${COLORS.line}`,
            }}
          >
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "13px 0",
                borderBottom: `2.5px solid ${COLORS.accent}`,
                fontSize: 13.5,
                fontWeight: 600,
                color: COLORS.ink,
              }}
            >
              <Clock size={14} color={COLORS.accent} /> History
            </div>
            <div
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 6,
                padding: "13px 0",
                borderBottom: "2.5px solid transparent",
                fontSize: 13.5,
                fontWeight: 500,
                color: COLORS.inkMuted,
              }}
            >
              <Settings size={14} /> Settings
            </div>
          </div>

          {/* Search & sub-tabs */}
          <div style={{ padding: "18px 20px 10px", display: "flex", flexDirection: "column", gap: 14 }}>
            <div
              style={{
                display: "inline-flex",
                alignSelf: "flex-start",
                borderRadius: 999,
                padding: 3,
                border: `1px solid ${COLORS.line}`,
                backgroundColor: "rgba(255,255,255,0.5)",
                fontSize: 12,
                fontWeight: 500,
              }}
            >
              <span
                style={{
                  padding: "5px 14px",
                  borderRadius: 999,
                  backgroundColor: COLORS.ink,
                  color: "#fff",
                }}
              >
                Chats
              </span>
              <span style={{ padding: "5px 14px", color: COLORS.inkSecondary }}>
                Checks (12)
              </span>
            </div>

            <div
              style={{
                height: 38,
                borderRadius: 999,
                border: `1px solid ${COLORS.line}`,
                backgroundColor: "rgba(255,255,255,0.72)",
                display: "flex",
                alignItems: "center",
                gap: 8,
                padding: "0 14px",
                fontSize: 13,
                color: COLORS.inkMuted,
              }}
            >
              <Search size={14} />
              <span>Search chats…</span>
            </div>

            <div
              style={{
                fontFamily: FONT_MONO,
                fontSize: 10.5,
                fontWeight: 600,
                letterSpacing: "0.08em",
                textTransform: "uppercase",
                color: COLORS.inkMuted,
                paddingLeft: 8,
                paddingTop: 6,
              }}
            >
              Today
            </div>
          </div>

          {/* Conversation rows — target row brightens decisively */}
          <div style={{ padding: "0 16px", display: "flex", flexDirection: "column", gap: 8 }}>
            {DRAWER_CHATS.map((chat) => {
              const isTarget = Boolean(chat.active);
              const hi = isTarget ? rowHover : 0;
              return (
                <div
                  key={chat.title}
                  style={{
                    padding: "13px 14px",
                    borderRadius: 16,
                    backgroundColor: isTarget
                      ? `rgba(249,236,236,${lerp(0.0, 0.96, hi)})`
                      : "transparent",
                    border: `1.5px solid ${
                      isTarget
                        ? `rgba(176,62,71,${lerp(0, 0.58, hi)})`
                        : "transparent"
                    }`,
                    boxShadow:
                      isTarget && hi > 0.1
                        ? `0 8px 24px rgba(176,62,71,${(hi * 0.16).toFixed(2)})`
                        : "none",
                    transform:
                      isTarget
                        ? `scale(${1 + hi * 0.025 - clickRow * 0.03})`
                        : "none",
                    display: "flex",
                    alignItems: "center",
                    gap: 12,
                  }}
                >
                  <MessageSquare
                    size={16}
                    color={isTarget && hi > 0.3 ? COLORS.accent : COLORS.inkMuted}
                    style={{ flexShrink: 0 }}
                  />
                  <div style={{ minWidth: 0, flex: 1 }}>
                    <div
                      style={{
                        fontSize: 15,
                        fontWeight: isTarget && hi > 0.3 ? 600 : 500,
                        color: COLORS.ink,
                        whiteSpace: "nowrap",
                        overflow: "hidden",
                        textOverflow: "ellipsis",
                      }}
                    >
                      {chat.title}
                    </div>
                    <div
                      style={{
                        fontSize: 12,
                        color: COLORS.inkMuted,
                        marginTop: 2,
                        display: "flex",
                        alignItems: "center",
                        gap: 6,
                      }}
                    >
                      <span
                        style={{
                          width: 6,
                          height: 6,
                          borderRadius: "50%",
                          backgroundColor: chat.status,
                          display: "inline-block",
                        }}
                      />
                      {chat.meta}
                    </div>
                  </div>
                </div>
              );
            })}
          </div>
        </div>

        {/* Guided vector cursor inside camera space so it scales organically with zoom */}
        <VectorCursor
          x={cursorX}
          y={cursorY}
          clicking={Math.max(clickHistory, clickRow)}
          ripple={frame < 75 ? rippleHistory : rippleRow}
          opacity={1 - prog(frame, 128, 144, EASE.inCubic)}
          scale={lerp(1, 0.85, camZoomIn - camZoomOut)}
        />
      </div>
    </AbsoluteFill>
  );
};
