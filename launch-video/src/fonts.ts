import { loadFont } from "@remotion/fonts";
import { staticFile } from "remotion";

let loadPromise: Promise<unknown> | null = null;

export function ensureFontsLoaded(): Promise<unknown> {
  if (!loadPromise) {
    loadPromise = Promise.all([
      loadFont({
        family: "AxiaraInter",
        url: staticFile("fonts/inter-latin-wght-normal.woff2"),
        weight: "100 900",
        display: "block",
      }),
      loadFont({
        family: "AxiaraMono",
        url: staticFile("fonts/jetbrains-mono-latin-wght-normal.woff2"),
        weight: "100 800",
        display: "block",
      }),
    ]);
  }
  return loadPromise;
}
