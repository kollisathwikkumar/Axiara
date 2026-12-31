import test from "node:test";
import assert from "node:assert/strict";
import { randomBytes } from "node:crypto";
const testSecret = randomBytes(32).toString("base64");
import { allowedOrigin, createAuth } from "../src/auth.ts";

test("only Axiara Pages origins are accepted", () => {
  assert.equal(allowedOrigin("https://axiara-workspace.pages.dev"), true);
  assert.equal(allowedOrigin("https://abc123.axiara-workspace.pages.dev"), true);
  for (const origin of [null, "https://evil.example", "https://axiara-workspace.pages.dev.evil.example",
    "http://axiara-workspace.pages.dev", "https://other.pages.dev"]) assert.equal(allowedOrigin(origin), false);
  assert.equal(createAuth({}), null);
});

import { handleAuth, googleEnabled, PUBLIC_ORIGIN } from "../src/auth.ts";

test("Google requires both credentials and is not available by default", async () => {
  assert.equal(googleEnabled({ GOOGLE_CLIENT_ID: "test" }), false);
  assert.equal(googleEnabled({ GOOGLE_CLIENT_ID: "test", GOOGLE_CLIENT_SECRET: "test" }), true);
  const env = { BETTER_AUTH_SECRET: testSecret };
  const config = await handleAuth(new Request("https://api.example/api/auth/config"), env);
  assert.deepEqual(await config.json(), { google: false, passwordReset: false });
  const post = path => new Request("https://api.example" + path, {
    method: "POST", headers: { Origin: PUBLIC_ORIGIN, "Content-Type": "application/json" }, body: "{}",
  });
  assert.equal((await handleAuth(post("/api/auth/sign-in/social"), env)).status, 503);
  assert.equal((await handleAuth(post("/api/auth/request-password-reset"), env)).status, 503);
});

test("OAuth start and reset reject untrusted origins", async () => {
  const env = { BETTER_AUTH_SECRET: testSecret, GOOGLE_CLIENT_ID: "test", GOOGLE_CLIENT_SECRET: "test" };
  for (const path of ["/api/auth/sign-in/social", "/api/auth/request-password-reset", "/api/auth/reset-password"]) {
    const res = await handleAuth(new Request("https://api.example" + path, {
      method: "POST", headers: { Origin: "https://evil.example" }, body: "{}",
    }), env);
    assert.equal(res.status, 403);
  }
});
