import path from "node:path";
import { fileURLToPath } from "node:url";
import { mkdirSync } from "node:fs";
import { bundle } from "@remotion/bundler";
import { renderMedia, renderStill, selectComposition } from "@remotion/renderer";

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const rootDir = path.resolve(__dirname, "..");
const outDir = path.join(rootDir, "out");
mkdirSync(outDir, { recursive: true });

const browserExecutable = path.join(
  rootDir,
  "node_modules/.remotion/chrome-headless-shell/mac-arm64/chrome-headless-shell-mac-arm64/chrome-headless-shell"
);

console.log("Bundling AxiaraLaunch...");
const serveUrl = await bundle({
  entryPoint: path.join(rootDir, "src/index.ts"),
  onProgress: () => {},
});

const composition = await selectComposition({
  serveUrl,
  id: "AxiaraLaunch",
  browserExecutable,
});

console.log(
  `Composition: ${composition.width}x${composition.height} @ ${composition.fps}fps, ${composition.durationInFrames} frames (${(
    composition.durationInFrames / composition.fps
  ).toFixed(1)}s)`
);

const outputMp4 = path.join(outDir, "axiara-launch.mp4");
let lastPct = -1;

await renderMedia({
  composition,
  serveUrl,
  codec: "h264",
  audioCodec: "aac",
  audioBitrate: "192k",
  pixelFormat: "yuv420p",
  crf: 18,
  concurrency: 4,
  outputLocation: outputMp4,
  browserExecutable,
  onProgress: ({ progress }) => {
    const pct = Math.floor(progress * 100);
    if (pct >= lastPct + 10) {
      lastPct = pct;
      console.log(`Render progress: ${pct}%`);
    }
  },
});

const posterPng = path.join(outDir, "axiara-launch-poster.png");
await renderStill({
  composition,
  serveUrl,
  frame: 1636,
  output: posterPng,
  browserExecutable,
});

console.log(`Done!\n  Video:  ${outputMp4}\n  Poster: ${posterPng}`);
