import { defineCloudflareOptions } from "@sentry/cloudflare";
import type { ExhaustiveDataCollection } from "@sentry/cloudflare";

interface SentryRuntimeEnv {
  SENTRY_DSN?: string;
  SENTRY_ENVIRONMENT?: string;
  SENTRY_TRACES_SAMPLE_RATE?: string;
}

export default defineCloudflareOptions((rawEnv) => {
  const env = rawEnv as SentryRuntimeEnv;
  const environment = env.SENTRY_ENVIRONMENT?.trim() || "production";
  const rawSampleRate = env.SENTRY_TRACES_SAMPLE_RATE?.trim();
  const parsedSampleRate = rawSampleRate ? Number(rawSampleRate) : Number.NaN;
  const tracesSampleRate =
    Number.isFinite(parsedSampleRate) && parsedSampleRate >= 0 && parsedSampleRate <= 1
      ? parsedSampleRate
      : environment === "production"
        ? 0.1
        : 1.0;

  return {
    dsn: env.SENTRY_DSN?.trim() || undefined,
    environment,
    tracesSampleRate,
    // Axiara enforces strict privacy defaults: avoid shipping user info,
    // cookies, headers, bodies, query strings, AI prompts/outputs, or DB payloads.
    dataCollection: {
      userInfo: false,
      cookies: false,
      httpHeaders: false,
      httpBodies: [],
      urlQueryParams: false,
      graphQL: { document: false, variables: false },
      genAI: { inputs: false, outputs: false },
      mcp: { inputs: false, outputs: false },
      databaseQueryData: false,
      queues: false,
      hostName: false,
      stackFrameVariables: false,
      frameContextLines: 5,
    } satisfies ExhaustiveDataCollection,
  };
});
