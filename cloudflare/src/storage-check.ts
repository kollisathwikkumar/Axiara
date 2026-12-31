import { b2Configured, createB2Store, sha256, type B2Env } from "./objects.ts";

// Caller must authenticate and authorize the workspace before invoking this.
export async function checkB2(env: B2Env, tenant: string, fetcher: typeof fetch = fetch): Promise<Response> {
  const reply = (body: object, status = 200) => Response.json(body, {
    status,
    headers: {
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Referrer-Policy": "no-referrer",
    },
  });
  if (!b2Configured(env)) return reply({ reason_code: "B2_NOT_CONFIGURED" }, 503);
  const bytes = crypto.getRandomValues(new Uint8Array(32));
  try {
    const store = createB2Store(env, fetcher);
    const hash = await store.putArtifact(tenant, bytes);
    try {
      const actual = await store.getArtifact(tenant, hash);
      if (!actual || await sha256(actual) !== hash) throw new Error("B2_CHECK_FAILED");
    } finally {
      await store.deleteProbe(tenant, hash);
    }
    return reply({ status: "ok", backend: "b2", checks: ["write", "read", "sha256", "delete"] });
  } catch {
    return reply({ reason_code: "B2_CHECK_FAILED" }, 502);
  }
}
