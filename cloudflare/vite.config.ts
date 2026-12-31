import { defineConfig } from "vite";
import { cloudflare } from "@cloudflare/vite-plugin";
import { sentryCloudflareVitePlugin } from "@sentry/cloudflare/vite";
import { sentryVitePlugin } from "@sentry/bundler-plugins/vite";

export default defineConfig({
  plugins: [
    cloudflare(),
    sentryCloudflareVitePlugin(),
    // Must stay last so source maps reflect all preceding transforms.
    // Reads SENTRY_AUTH_TOKEN from the environment or gitignored .env.sentry-build-plugin.
    sentryVitePlugin({
      org: "axiara-r1",
      project: "axiara-edge",
      authToken: process.env.SENTRY_AUTH_TOKEN,
    }),
  ],
  build: {
    sourcemap: "hidden",
  },
});
