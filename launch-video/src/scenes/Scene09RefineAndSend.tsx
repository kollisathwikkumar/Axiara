import React from "react";
import { AbsoluteFill, useCurrentFrame } from "remotion";
import { Database, ShieldCheck, Sigma } from "lucide-react";
import { COLORS, EASE, prog, lerp, typedText } from "../theme";
import { MeadowBackground, VectorCursor } from "../components/Primitives";
import { AxiaraComposer, type ComposerAttachment } from "../components/AxiaraComposer";

const INSTRUCTION =
  "Guard denominator x ≠ a; handle b = 2a → no real solution.";

const ATTACHMENTS: ComposerAttachment[] = [
  { name: "claim_rational.tex", meta: "AST", icon: <Sigma size={15} color={COLORS.hillWarm} /> },
  { name: "ghcn-sample.csv", meta: "4 rows", icon: <Database size={15} color={COLORS.hillWarm} /> },
  { name: "policy_local.json", meta: "v4", icon: <ShieldCheck size={15} color={COLORS.hillWarm} /> },
];

/**
 * 00:32.7–00:35.7 (90f) · Typing over attachments
 * A refined instruction line appears ABOVE the existing docked attachments.
 * The pointer returns smoothly to the exact same circular crimson send button.
 */
export const Scene09RefineAndSend: React.FC = () => {
  const frame = useCurrentFrame();

  const typed = typedText(INSTRUCTION, frame, 4, 48);
  const showCaret = frame < 58 && Math.floor(frame / 6) % 2 === 0;

  // Gentle camera drift framing the composer, then slight zoom to send button
  const camScale = lerp(1.26, 1.38, prog(frame, 44, 78, EASE.inOutCubic));
  const camX = lerp(0, -180, prog(frame, 44, 78, EASE.inOutCubic));
  const camY = lerp(20, -48, prog(frame, 44, 78, EASE.inOutCubic));

  const cursorMove = prog(frame, 44, 68, EASE.inOutCubic);
  const cursorX = lerp(1100, 1378, cursorMove);
  const cursorY = lerp(470, 622, cursorMove);

  const click = prog(frame, 70, 75, EASE.sharp) * (1 - prog(frame, 75, 82, EASE.sharp));
  const ripple = prog(frame, 70, 88, EASE.outExpo);
  const outFade = prog(frame, 80, 90, EASE.inCubic);

  return (
    <AbsoluteFill style={{ overflow: "hidden", backgroundColor: COLORS.bg }}>
      <MeadowBackground darkBottom={0.56} blur={3} />

      <div
        style={{
          position: "absolute",
          inset: 0,
          transformOrigin: "960px 540px",
          transform: `translate(${camX}px, ${camY}px) scale(${camScale})`,
          opacity: 1 - outFade * 0.2,
        }}
      >
        <div
          style={{
            position: "absolute",
            left: 500,
            top: 392,
          }}
        >
          <AxiaraComposer
            width={920}
            topInstructionText={typed}
            caretInTop
            showCaret={showCaret}
            attachments={ATTACHMENTS}
            promptText="Verify guarded equivalence over all real parameters a, b ∈ ℝ."
            sendActive
            sendPress={click}
            sendGlow={click > 0 ? 1 : prog(frame, 52, 68, EASE.outQuint) * 0.6}
            minBodyHeight={74}
          />
        </div>

        <VectorCursor
          x={cursorX}
          y={cursorY}
          clicking={click}
          ripple={ripple}
          opacity={prog(frame, 40, 50, EASE.outQuint)}
          scale={0.86}
        />
      </div>
    </AbsoluteFill>
  );
};
