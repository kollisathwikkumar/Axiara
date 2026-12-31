"use client";

import { useEffect, useRef } from "react";

interface Particle {
  x: number;
  y: number;
  hx: number;
  hy: number;
  vx: number;
  vy: number;
  size: number;
  phase: number;
  tint: number; // 0 = warm ivory, 1 = terracotta/crimson accent
}

export interface ParticleWordmarkProps {
  text?: string;
  theme?: "light" | "dark";
  className?: string;
}

/**
 * Interactive fine-grain particle wordmark rendered on a high-DPI 2D canvas.
 * Samples the real loaded font glyphs into thousands of luminous grains that
 * gently breathe at rest, part and warm toward terracotta/crimson around the
 * cursor, and spring smoothly back into crisp letterforms.
 */
export function ParticleWordmark({
  text = "Axiara",
  theme = "light",
  className = "",
}: ParticleWordmarkProps) {
  const hostRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);

  useEffect(() => {
    const host = hostRef.current;
    const canvas = canvasRef.current;
    if (!host || !canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    let particles: Particle[] = [];
    let width = 0;
    let height = 0;
    let dpr = 1;
    let raf = 0;
    let visible = true;
    let time = 0;
    const pointer = { x: -9999, y: -9999, active: false };

    const buildParticles = () => {
      const rect = host.getBoundingClientRect();
      width = Math.max(1, Math.round(rect.width));
      height = Math.max(1, Math.round(rect.height));
      dpr = Math.min(window.devicePixelRatio || 1, 2);

      canvas.width = Math.round(width * dpr);
      canvas.height = Math.round(height * dpr);
      ctx.setTransform(dpr, 0, 0, dpr, 0, 0);

      // Rasterize the wordmark onto an offscreen canvas using Inter
      const off = document.createElement("canvas");
      off.width = width;
      off.height = height;
      const octx = off.getContext("2d");
      if (!octx) return;

      const fontSize = Math.max(64, Math.min(width * 0.21, height * 0.72, 230));
      octx.clearRect(0, 0, width, height);
      octx.fillStyle = "#ffffff";
      octx.textAlign = "center";
      octx.textBaseline = "middle";
      octx.font = `600 ${fontSize}px Inter, -apple-system, BlinkMacSystemFont, sans-serif`;
      // Subtle tight tracking via letterSpacing when supported
      if ("letterSpacing" in octx) {
        (octx as CanvasRenderingContext2D & { letterSpacing: string }).letterSpacing = "-0.04em";
      }
      octx.fillText(text, width / 2, height / 2);

      const data = octx.getImageData(0, 0, width, height).data;
      const step = width < 640 ? 3 : width < 1024 ? 3 : 4;
      const next: Particle[] = [];

      // Deterministic pseudo-random helper so every visit forms the same crisp dust texture
      let seed = 4219;
      const rand = () => {
        seed = (seed * 1664525 + 1013904223) >>> 0;
        return seed / 4294967296;
      };

      for (let y = 0; y < height; y += step) {
        for (let x = 0; x < width; x += step) {
          const alpha = data[(y * width + x) * 4 + 3];
          if (alpha > 90) {
            // Detect edges so the outline glows brighter like the fine-grain shader
            const left = x >= step ? data[(y * width + (x - step)) * 4 + 3] : 0;
            const right = x + step < width ? data[(y * width + (x + step)) * 4 + 3] : 0;
            const up = y >= step ? data[((y - step) * width + x) * 4 + 3] : 0;
            const down = y + step < height ? data[((y + step) * width + x) * 4 + 3] : 0;
            const isEdge = left < 90 || right < 90 || up < 90 || down < 90;

            const jitter = step * 0.45;
            const hx = x + (rand() - 0.5) * jitter;
            const hy = y + (rand() - 0.5) * jitter;
            const tint = isEdge ? 0.55 + rand() * 0.45 : rand() * 0.35;

            next.push({
              x: reduced ? hx : hx + (rand() - 0.5) * 28,
              y: reduced ? hy : hy + (rand() - 0.5) * 28,
              hx,
              hy,
              vx: 0,
              vy: 0,
              size: isEdge ? 1.7 + rand() * 0.8 : 1.35 + rand() * 0.75,
              phase: rand() * Math.PI * 2,
              tint,
            });
          }
        }
      }

      // Add a tiny delicate halo of ambient dust around the wordmark
      const haloCount = Math.min(180, Math.round(next.length * 0.04));
      for (let i = 0; i < haloCount && next.length > 0; i++) {
        const src = next[Math.floor(rand() * next.length)];
        const angle = rand() * Math.PI * 2;
        const dist = 10 + rand() * 34;
        const hx = src.hx + Math.cos(angle) * dist;
        const hy = src.hy + Math.sin(angle) * dist;
        next.push({
          x: hx,
          y: hy,
          hx,
          hy,
          vx: 0,
          vy: 0,
          size: 0.7 + rand() * 0.65,
          phase: rand() * Math.PI * 2,
          tint: 0.9,
        });
      }

      particles = next;
    };

    const draw = () => {
      ctx.clearRect(0, 0, width, height);
      const radius = width < 640 ? 90 : 140;
      const radiusSq = radius * radius;

      for (let i = 0; i < particles.length; i++) {
        const p = particles[i];

        let proximity = 0;
        if (pointer.active && !reduced) {
          const dx = p.x - pointer.x;
          const dy = p.y - pointer.y;
          const dSq = dx * dx + dy * dy;
          if (dSq < radiusSq && dSq > 0.01) {
            const d = Math.sqrt(dSq);
            proximity = 1 - d / radius;
            const force = proximity * proximity * 6.8;
            const nx = dx / d;
            const ny = dy / d;
            // Repel outward with a delicate tangential swirl
            p.vx += (nx - ny * 0.25) * force;
            p.vy += (ny + nx * 0.25) * force;
          }
        }

        if (!reduced) {
          // Subtle living breath around each particle's home coordinate
          const driftX = Math.sin(time * 0.9 + p.phase) * 0.65;
          const driftY = Math.cos(time * 0.75 + p.phase * 1.3) * 0.65;
          p.vx += (p.hx + driftX - p.x) * 0.085;
          p.vy += (p.hy + driftY - p.y) * 0.085;
          p.vx *= 0.82;
          p.vy *= 0.82;
          p.x += p.vx;
          p.y += p.vy;
        }

        // Theme-aware dust colors:
        // - light (cream #F7F3F2): deep oxblood (#281110) shifting toward crimson (#B03E47) near cursor
        // - dark (#140708): cloud ivory (#F8EDED) shifting toward terracotta/crimson near cursor
        const heat = Math.min(1, p.tint * 0.35 + proximity * 0.9);
        let r: number;
        let g: number;
        let b: number;
        let alpha: number;
        const shimmer = reduced ? 1 : 0.8 + 0.2 * Math.sin(time * 1.6 + p.phase);
        if (theme === "light") {
          r = Math.round(22 + heat * 124);
          g = Math.round(7 + heat * 24);
          b = Math.round(7 + heat * 32);
          alpha = Math.min(1, (0.88 + heat * 0.12) * shimmer + proximity * 0.15);
        } else {
          r = Math.round(248 - heat * 24);
          g = Math.round(237 - heat * 96);
          b = Math.round(237 - heat * 114);
          alpha = Math.min(1, (0.62 + heat * 0.36) * shimmer + proximity * 0.25);
        }

        ctx.fillStyle = `rgba(${r},${g},${b},${alpha.toFixed(3)})`;
        ctx.fillRect(p.x - p.size * 0.5, p.y - p.size * 0.5, p.size, p.size);
      }
    };

    const tick = () => {
      if (!visible || reduced) {
        raf = 0;
        return;
      }
      time += 0.016;
      draw();
      raf = requestAnimationFrame(tick);
    };

    const kick = () => {
      if (!raf && visible && !reduced) {
        raf = requestAnimationFrame(tick);
      }
    };

    const onMove = (e: PointerEvent) => {
      const rect = host.getBoundingClientRect();
      pointer.x = e.clientX - rect.left;
      pointer.y = e.clientY - rect.top;
      pointer.active = true;
      kick();
    };

    const onLeave = () => {
      pointer.active = false;
    };

    let disposed = false;

    buildParticles();
    draw();
    kick();

    // Rebuild once web fonts finish loading so particles match Inter precisely
    document.fonts?.ready.then(() => {
      if (disposed) return;
      buildParticles();
      draw();
    });

    const ro = new ResizeObserver(() => {
      if (disposed) return;
      buildParticles();
      draw();
    });
    ro.observe(host);

    const io = new IntersectionObserver(([entry]) => {
      visible = entry.isIntersecting;
      if (visible) kick();
    });
    io.observe(host);

    host.addEventListener("pointermove", onMove);
    host.addEventListener("pointerleave", onLeave);

    return () => {
      disposed = true;
      cancelAnimationFrame(raf);
      ro.disconnect();
      io.disconnect();
      host.removeEventListener("pointermove", onMove);
      host.removeEventListener("pointerleave", onLeave);
    };
  }, [text, theme]);

  return (
    <div
      ref={hostRef}
      className={`relative w-full touch-pan-y select-none ${className}`}
      aria-label={text}
    >
      <canvas ref={canvasRef} className="block h-full w-full" aria-hidden="true" />
      <span className="sr-only">{text}</span>
    </div>
  );
}
