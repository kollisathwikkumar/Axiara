import { Easing, interpolate } from "remotion";

export const WIDTH = 1920;
export const HEIGHT = 1080;
export const FPS = 30;

// Exact 13-scene timing table matching the 54.8s studied beat sheet (00:00.0 – 00:54.8)
export const SCENES = {
  s01: { start: 0, dur: 81, label: "Pixel assembly" }, // 00:00.0–00:02.7
  s02: { start: 81, dur: 105, label: "Stepped color wipe" }, // 00:02.7–00:06.2
  s03: { start: 186, dur: 120, label: "Window mosaic pullback" }, // 00:06.2–00:10.2
  s04: { start: 306, dur: 108, label: "Split columns" }, // 00:10.2–00:13.8
  s05: { start: 414, dur: 135, label: "Badge to corner icon" }, // 00:13.8–00:18.3
  s06: { start: 549, dur: 144, label: "Cursor guided zoom" }, // 00:18.3–00:23.1
  s07: { start: 693, dur: 165, label: "Cards collapse to attachments" }, // 00:23.1–00:28.6
  s08: { start: 858, dur: 123, label: "Click and pullback" }, // 00:28.6–00:32.7
  s09: { start: 981, dur: 90, label: "Typing over attachments" }, // 00:32.7–00:35.7
  s10: { start: 1071, dur: 123, label: "Progressive disclosure" }, // 00:35.7–00:39.8
  s11: { start: 1194, dur: 54, label: "Brief text interlude" }, // 00:39.8–00:41.6
  s12: { start: 1248, dur: 210, label: "Persistent split view" }, // 00:41.6–00:48.6
  s13: { start: 1458, dur: 186, label: "Status to brand gradient" }, // 00:48.6–00:54.8
} as const;

export const TOTAL_FRAMES = 1644; // 54.8s * 30fps

// Palette derived directly from Axiara frontend/src/app/globals.css & hero artwork
export const COLORS = {
  bg: "#f7f3f2",
  surface: "#fcf9f9",
  surfaceSubtle: "#ede6e5",
  ink: "#281110",
  inkHover: "#3e1b1a",
  inkSecondary: "#5e3839",
  inkMuted: "#7a6364",
  line: "#e2d8d6",
  lineStrong: "#cfc1be",
  accent: "#b03e47",
  accentBright: "#c24f58",
  accentHover: "#8f2f37",
  accentSoft: "#f9ecec",
  skyMuted: "#b8c0c5",
  hillWarm: "#e2a187",
  cloudIvory: "#f2ddd7",
  deepOxblood: "#200c0d",
  midOxblood: "#4a1d1d",
  crimson: "#8b3236",
  cream: "#f8eded",
  pureWhite: "#ffffff",
  // Semantic status
  proved: "#226853",
  provedBright: "#288267",
  provedBg: "#ecf4f1",
  provedBorder: "#b8d7cb",
  tested: "#9c5732",
  testedBg: "#faf0e9",
  testedBorder: "#e8cbb8",
  disproved: "#8b1b28",
  disprovedBg: "#f9ebed",
  disprovedBorder: "#e2bdc2",
  unknown: "#4d5e68",
  unknownBg: "#edf1f3",
  unknownBorder: "#cbd4d9",
} as const;

// Axiara's stepped-horizon gradient stops (matches ScrollGradientReveal on landing page)
export const HORIZON_BANDS = [
  "#f2ddd7",
  "#e2a187",
  "#c24f58",
  "#8b3236",
  "#4a1d1d",
  "#200c0d",
] as const;

export const FONT_SANS = '"AxiaraInter", ui-sans-serif, system-ui, sans-serif';
export const FONT_MONO = '"AxiaraMono", ui-monospace, SFMono-Regular, monospace';

// Precision bezier curves crafted for product launch films
export const EASE = {
  outExpo: Easing.bezier(0.16, 1, 0.3, 1),
  outQuint: Easing.bezier(0.22, 1, 0.36, 1),
  inOutCubic: Easing.bezier(0.65, 0, 0.35, 1),
  inOutQuart: Easing.bezier(0.76, 0, 0.24, 1),
  outBack: Easing.bezier(0.34, 1.42, 0.64, 1),
  inCubic: Easing.bezier(0.32, 0, 0.67, 0),
  sharp: Easing.bezier(0.2, 0.8, 0.2, 1),
};

export function prog(
  frame: number,
  start: number,
  end: number,
  easing: (t: number) => number = EASE.outQuint
): number {
  return interpolate(frame, [start, end], [0, 1], {
    extrapolateLeft: "clamp",
    extrapolateRight: "clamp",
    easing,
  });
}

export function lerp(a: number, b: number, t: number): number {
  return a + (b - a) * t;
}

export function typedText(
  text: string,
  frame: number,
  start: number,
  end: number
): string {
  const t = prog(frame, start, end, Easing.linear);
  const count = Math.round(text.length * t);
  return text.slice(0, count);
}
