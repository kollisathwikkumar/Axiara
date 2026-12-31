import { bindings, defineConfig } from "cf/config";
import * as entrypoint from "./src/index.ts" with { type: "cf-worker" };

export default defineConfig(({ mode }) => ({
  worker: {
    name: "axiara-api",
    compatibilityDate: "2026-12-29",
    entrypoint,
    observability: { enabled: true, traces: { enabled: true } },
    env: {
      DB: bindings.d1({ id: "4f4c6bc4-2b23-4cc1-8874-56c926170c02", name: "axiara-production" }),
      B2_BUCKET: bindings.text("axiara-storage-prod"),
      B2_ENDPOINT: bindings.text("https://s3.us-west-004.backblazeb2.com"),
      CF_VERSION_METADATA: bindings.versionMetadata(),
      SENTRY_DSN: bindings.secret(),
      SENTRY_ENVIRONMENT: bindings.text(mode === "development" ? "development" : "production"),
    },
  },
}));
