"use client";

import { useId } from "react";

import { cn } from "@/lib/utils";

export interface CoolBlobEffectProps {
  className?: string;
}

/**
 * Real liquid-merging metaball background adapted from @h0bb5's cool-blob-effect
 * using the `move`, `wobble`, and `rotate` keyframes in globals.css.
 * Uses an isolated SVG alpha-threshold gooey filter so solid circles physically
 * merge and pinch apart like liquid while keeping the #F7F3F2 cream ground intact.
 */
export function CoolBlobEffect({ className }: CoolBlobEffectProps) {
  const uid = useId().replace(/:/g, "");
  const filterId = `axiara-goo-${uid}`;

  return (
    <div
      aria-hidden="true"
      className={cn(
        "pointer-events-none absolute inset-0 overflow-hidden select-none",
        className,
      )}
    >
      {/* Isolated SVG metaball filter definition (alpha-only threshold = transparent bg) */}
      <svg className="absolute h-0 w-0" aria-hidden="true">
        <defs>
          <filter id={filterId} x="-50%" y="-50%" width="200%" height="200%">
            <feGaussianBlur in="SourceGraphic" stdDeviation="24" result="blur" />
            <feColorMatrix
              in="blur"
              mode="matrix"
              values="1 0 0 0 0  0 1 0 0 0  0 0 1 0 0  0 0 0 26 -11"
              result="goo"
            />
          </filter>
        </defs>
      </svg>

      {/* Cluster 1 — sits prominently behind #overview (upper-right / center) */}
      <div
        className="absolute top-[2%] right-[6%] h-[420px] w-[420px] opacity-60"
        style={{ filter: `url(#${filterId})` }}
      >
        <div
          className="relative h-full w-full"
          style={{ animation: "rotate 24s linear infinite" }}
        >
          <div
            className="absolute top-[18%] left-[18%] h-[180px] w-[180px] rounded-full bg-[#E8B4A0]"
            style={{ animation: "move 7s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute right-[16%] bottom-[22%] h-[155px] w-[155px] rounded-full bg-[#D98884]"
            style={{ animation: "wobble 8.5s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute top-[34%] right-[24%] h-[120px] w-[120px] rounded-full bg-[#F0CFC4]"
            style={{ animation: "move 6s ease-in-out infinite alternate-reverse" }}
          />
        </div>
      </div>

      {/* Cluster 2 — signature metaball pair merging gently behind the Axiara particle wordmark */}
      <div
        className="absolute top-[24%] left-1/2 h-[480px] w-[560px] -translate-x-1/2 opacity-55"
        style={{ filter: `url(#${filterId})` }}
      >
        <div
          className="relative h-full w-full"
          style={{ animation: "rotate 28s linear infinite reverse" }}
        >
          <div
            className="absolute top-[22%] left-[18%] h-[200px] w-[200px] rounded-full bg-[#E6AC96]"
            style={{ animation: "wobble 9s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute right-[18%] bottom-[20%] h-[180px] w-[180px] rounded-full bg-[#D27E7B]"
            style={{ animation: "move 7.5s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute top-[40%] left-[40%] h-[130px] w-[130px] rounded-full bg-[#EFD0C6]"
            style={{ animation: "move 6.5s ease-in-out infinite alternate-reverse" }}
          />
        </div>
      </div>

      {/* Cluster 3 — soft cool-sky & rose pair framing #architecture and verdict ledger */}
      <div
        className="absolute bottom-[16%] -left-[4%] h-[440px] w-[440px] opacity-55"
        style={{ filter: `url(#${filterId})` }}
      >
        <div
          className="relative h-full w-full"
          style={{ animation: "rotate 30s linear infinite" }}
        >
          <div
            className="absolute top-[20%] left-[20%] h-[175px] w-[175px] rounded-full bg-[#C2CBD0]"
            style={{ animation: "move 8s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute right-[18%] bottom-[20%] h-[160px] w-[160px] rounded-full bg-[#E6AF9B]"
            style={{ animation: "wobble 9.5s ease-in-out infinite alternate" }}
          />
        </div>
      </div>

      {/* Cluster 4 — lower-right rose/terracotta pair behind CTA & footer */}
      <div
        className="absolute right-[-4%] bottom-[2%] h-[380px] w-[380px] opacity-50"
        style={{ filter: `url(#${filterId})` }}
      >
        <div
          className="relative h-full w-full"
          style={{ animation: "rotate 26s linear infinite reverse" }}
        >
          <div
            className="absolute top-[18%] left-[18%] h-[155px] w-[155px] rounded-full bg-[#D98884]"
            style={{ animation: "wobble 7.5s ease-in-out infinite alternate" }}
          />
          <div
            className="absolute right-[18%] bottom-[20%] h-[145px] w-[145px] rounded-full bg-[#EDC8BC]"
            style={{ animation: "move 8.5s ease-in-out infinite alternate-reverse" }}
          />
        </div>
      </div>
    </div>
  );
}

export const Component = CoolBlobEffect;
export default CoolBlobEffect;
