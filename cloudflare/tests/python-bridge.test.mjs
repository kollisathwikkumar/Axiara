import test from "node:test";
import assert from "node:assert/strict";
import {
  bridgeConfigured,
  forwardToPythonApi,
  mintBridgeAssertion,
  shouldBridgePath,
  verifyBridgeAssertion,
} from "../src/python-bridge.ts";

test("signed Worker->API bridge assertions support rotation, expiry, and path routing", async () => {
  const s1 = "1".repeat(40);
  const s2 = "2".repeat(40);
  const now = Math.floor(Date.now() / 1000);

  const tok = await mintBridgeAssertion({
    secret: s1,
    kid: "k1",
    userId: "user-abc",
    email: "alice@example.com",
    jti: "nonce-1234567890-abcdef",
    ttlSeconds: 60,
    nowSeconds: now,
  });
  const ok = await verifyBridgeAssertion({ token: tok, keyring: { k1: s1, k2: s2 }, nowSeconds: now });
  assert.equal(ok.ok, true);
  assert.equal(ok.sub, "user-abc");
  assert.equal(ok.kid, "k1");

  const wrongKey = await verifyBridgeAssertion({ token: tok, keyring: { k2: s2 }, nowSeconds: now });
  assert.equal(wrongKey.ok, false);

  const expired = await verifyBridgeAssertion({ token: tok, keyring: { k1: s1 }, nowSeconds: now + 120 });
  assert.equal(expired.ok, false);

  assert.equal(shouldBridgePath("/v1/contracts"), true);
  assert.equal(shouldBridgePath("/v1/runs/123/revisions"), true);
  assert.equal(shouldBridgePath("/v1/workspaces"), true);
  assert.equal(shouldBridgePath("/v1/workspaces/w1/memberships"), true);
  assert.equal(shouldBridgePath("/v1/workspaces/w1/memberships/u2"), true);
  assert.equal(shouldBridgePath("/v1/workspaces/w1/transfer-owner"), true);
  assert.equal(shouldBridgePath("/v1/sources/s1/ingestions"), true);
  assert.equal(shouldBridgePath("/v1/ask"), true);
  assert.equal(shouldBridgePath("/v1/conversations"), true);
  assert.equal(shouldBridgePath("/v1/privacy/policy"), true);
  assert.equal(shouldBridgePath("/v1/privacy/decisions"), true);
  assert.equal(shouldBridgePath("/v1/settings"), true);
  assert.equal(shouldBridgePath("/v1/auth/me"), false);
  assert.equal(shouldBridgePath("/v1/legacy/runs"), false);
  assert.equal(shouldBridgePath("/health"), false);

  assert.equal(bridgeConfigured({}), false);
  assert.equal(
    bridgeConfigured({
      PYTHON_API_ORIGIN: "http://insecure.example",
      BRIDGE_ASSERTION_SECRET: s1,
      BRIDGE_ACTIVE_KID: "k1",
    }),
    false,
  );
  assert.equal(
    bridgeConfigured({
      PYTHON_API_ORIGIN: "https://api.example.com",
      BRIDGE_ASSERTION_SECRET: s1,
      BRIDGE_ACTIVE_KID: "k1",
    }),
    true,
  );
});

test("forwardToPythonApi strips cookies and browser auth headers and attaches signed assertion", async () => {
  const s1 = "a".repeat(40);
  let capturedHeaders = null;
  let capturedUrl = "";
  let capturedSignal = null;
  const req = new Request("https://axiara-api.sathwikkumar271.workers.dev/v1/contracts?limit=5", {
    method: "GET",
    headers: {
      Cookie: "better-auth.session_token=secret-cookie",
      Authorization: "Bearer forged-browser-token",
      "X-User-Id": "forged-admin",
      "X-Workspace-Id": "11111111-1111-1111-1111-111111111111",
      "X-Correlation-Id": "corr-123",
    },
  });
  const resp = await forwardToPythonApi(
    req,
    { PYTHON_API_ORIGIN: "https://python.axiara.example", BRIDGE_ASSERTION_SECRET: s1, BRIDGE_ACTIVE_KID: "k1" },
    { id: "real-user-1", email: "real@example.com" },
    async (url, init) => {
      capturedUrl = String(url);
      capturedHeaders = new Headers(init.headers);
      capturedSignal = init.signal ?? null;
      return Response.json({ ok: true });
    },
  );
  assert.equal(resp.status, 200);
  assert.equal(resp.headers.get("X-Axiara-Authority"), "python-api");
  assert.equal(resp.headers.get("X-Content-Type-Options"), "nosniff");
  assert.equal(resp.headers.get("X-Frame-Options"), "DENY");
  assert.equal(resp.headers.get("Referrer-Policy"), "no-referrer");
  assert.equal(resp.headers.get("Cache-Control"), "no-store");
  assert.ok(capturedSignal instanceof AbortSignal);
  assert.equal(capturedUrl, "https://python.axiara.example/v1/contracts?limit=5");
  assert.equal(capturedHeaders.get("Cookie"), null);
  assert.equal(capturedHeaders.get("Authorization"), null);
  assert.equal(capturedHeaders.get("X-User-Id"), null);
  assert.equal(capturedHeaders.get("X-Workspace-Id"), "11111111-1111-1111-1111-111111111111");
  assert.equal(capturedHeaders.get("X-Correlation-Id"), "corr-123");
  const verified = await verifyBridgeAssertion({
    token: capturedHeaders.get("X-Axiara-Assertion"),
    keyring: { k1: s1 },
  });
  assert.equal(verified.ok, true);
  assert.equal(verified.sub, "real-user-1");
});
