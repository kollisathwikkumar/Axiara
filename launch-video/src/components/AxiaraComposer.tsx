import React from "react";
import { ArrowUp, FileUp, Paperclip, Plus, X } from "lucide-react";
import { COLORS, FONT_MONO, FONT_SANS } from "../theme";
import { GlassCardDark } from "./Primitives";

export interface ComposerAttachment {
  name: string;
  meta?: string;
  icon?: React.ReactNode;
  opacity?: number;
  scale?: number;
}

export const AxiaraComposer: React.FC<{
  width?: number;
  promptText?: string;
  topInstructionText?: string;
  showCaret?: boolean;
  caretInTop?: boolean;
  attachments?: ComposerAttachment[];
  modelLabel?: string;
  sendActive?: boolean;
  sendPress?: number; // 0..1 compression
  sendGlow?: number; // 0..1 highlight ring
  placeholder?: string;
  minBodyHeight?: number;
}> = ({
  width = 920,
  promptText = "",
  topInstructionText,
  showCaret = false,
  caretInTop = false,
  attachments = [],
  modelLabel = "DeepSeek · local",
  sendActive = false,
  sendPress = 0,
  sendGlow = 0,
  placeholder = "Ask a question, paste an answer, or attach a CSV dataset...",
  minBodyHeight = 84,
}) => {
  const canSend =
    sendActive || promptText.length > 0 || attachments.length > 0;
  return (
    <GlassCardDark
      radius={28}
      style={{
        width,
        padding: 0,
      }}
    >
      {/* Optional new instruction line typed ABOVE existing attachments (Scene 09 signature move!) */}
      {topInstructionText !== undefined && (
        <div
          style={{
            position: "relative",
            zIndex: 2,
            padding: "18px 24px 14px",
            borderBottom: "1px solid rgba(248,237,237,0.14)",
            background: "rgba(255,244,242,0.05)",
            fontFamily: FONT_SANS,
            fontSize: 19,
            fontWeight: 500,
            lineHeight: 1.4,
            color: "#fff9f8",
            minHeight: 54,
            display: "flex",
            alignItems: "center",
          }}
        >
          <span>
            {topInstructionText}
            {showCaret && caretInTop && (
              <span
                style={{
                  display: "inline-block",
                  width: 2.5,
                  height: 21,
                  marginLeft: 2,
                  verticalAlign: "middle",
                  backgroundColor: COLORS.hillWarm,
                  borderRadius: 1,
                }}
              />
            )}
          </span>
        </div>
      )}

      {/* Attachments strip */}
      {attachments.length > 0 && (
        <div
          style={{
            position: "relative",
            zIndex: 2,
            display: "flex",
            flexWrap: "wrap",
            gap: 10,
            padding: "14px 20px",
            borderBottom: "1px solid rgba(248,237,237,0.14)",
          }}
        >
          {attachments.map((att) => (
            <div
              key={att.name}
              style={{
                display: "inline-flex",
                alignItems: "center",
                gap: 8,
                height: 36,
                padding: "0 12px 0 10px",
                borderRadius: 12,
                background: "rgba(255,248,246,0.14)",
                border: "1px solid rgba(255,244,242,0.28)",
                boxShadow: "inset 0 1px 0 rgba(255,255,255,0.28)",
                color: "#fcf6f5",
                fontFamily: FONT_MONO,
                fontSize: 13.5,
                fontWeight: 500,
                opacity: att.opacity ?? 1,
                transform: `scale(${att.scale ?? 1})`,
              }}
            >
              {att.icon ?? (
                <FileUp size={15} color={COLORS.hillWarm} strokeWidth={2} />
              )}
              <span>{att.name}</span>
              {att.meta && (
                <span
                  style={{
                    fontSize: 11.5,
                    color: "rgba(248,237,237,0.62)",
                    marginLeft: 2,
                  }}
                >
                  {att.meta}
                </span>
              )}
              <X
                size={13}
                color="rgba(248,237,237,0.55)"
                strokeWidth={2}
                style={{ marginLeft: 4 }}
              />
            </div>
          ))}
        </div>
      )}

      {/* Body text area */}
      <div
        style={{
          position: "relative",
          zIndex: 2,
          padding: "20px 24px 12px",
          minHeight: minBodyHeight,
          fontFamily: FONT_SANS,
          fontSize: 20,
          lineHeight: 1.5,
          color: promptText ? "#fff9f8" : "rgba(255,245,244,0.62)",
        }}
      >
        {promptText ? (
          <span>
            {promptText}
            {showCaret && !caretInTop && (
              <span
                style={{
                  display: "inline-block",
                  width: 2.5,
                  height: 22,
                  marginLeft: 2,
                  verticalAlign: "middle",
                  backgroundColor: COLORS.hillWarm,
                  borderRadius: 1,
                }}
              />
            )}
          </span>
        ) : (
          <span>
            {placeholder}
            {showCaret && !caretInTop && (
              <span
                style={{
                  display: "inline-block",
                  width: 2.5,
                  height: 22,
                  marginLeft: 2,
                  verticalAlign: "middle",
                  backgroundColor: COLORS.hillWarm,
                  borderRadius: 1,
                }}
              />
            )}
          </span>
        )}
      </div>

      {/* Bottom controls row matching FrostedComposer */}
      <div
        style={{
          position: "relative",
          zIndex: 2,
          display: "flex",
          alignItems: "center",
          justifyContent: "space-between",
          padding: "6px 18px 16px",
        }}
      >
        <div style={{ display: "flex", alignItems: "center", gap: 10 }}>
          <div
            style={{
              width: 38,
              height: 38,
              borderRadius: "50%",
              background: "rgba(248,237,237,0.10)",
              border: "1px solid rgba(248,237,237,0.28)",
              display: "flex",
              alignItems: "center",
              justifyContent: "center",
              color: "#f8eded",
            }}
          >
            <Plus size={18} strokeWidth={2} />
          </div>
          <div
            style={{
              display: "inline-flex",
              alignItems: "center",
              gap: 7,
              height: 38,
              padding: "0 14px",
              borderRadius: 999,
              color: "rgba(248,237,237,0.88)",
              fontSize: 15,
              fontWeight: 500,
            }}
          >
            <Paperclip size={15} strokeWidth={2} />
            <span>Attach</span>
          </div>
          <span
            style={{
              fontSize: 13.5,
              fontWeight: 500,
              color: "rgba(248,237,237,0.68)",
              paddingLeft: 4,
            }}
          >
            {modelLabel}
          </span>
        </div>

        {/* Circular crimson Verify arrow button */}
        <div
          style={{
            position: "relative",
            width: 46,
            height: 46,
            borderRadius: "50%",
            display: "flex",
            alignItems: "center",
            justifyContent: "center",
            background: canSend ? COLORS.accent : "rgba(248,237,237,0.14)",
            border: canSend
              ? "1px solid rgba(248,237,237,0.42)"
              : "1px solid rgba(248,237,237,0.26)",
            boxShadow:
              sendGlow > 0.01
                ? `0 0 0 ${4 + sendGlow * 10}px rgba(176,62,71,${(
                    sendGlow * 0.36
                  ).toFixed(2)}), 0 10px 26px rgba(176,62,71,0.45)`
                : canSend
                  ? "0 8px 22px rgba(176,62,71,0.38)"
                  : "none",
            transform: `scale(${1 - sendPress * 0.14})`,
          }}
        >
          <ArrowUp
            size={20}
            strokeWidth={2.4}
            color={canSend ? "#ffffff" : "rgba(248,237,237,0.72)"}
          />
        </div>
      </div>
    </GlassCardDark>
  );
};
