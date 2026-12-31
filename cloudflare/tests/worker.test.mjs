import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.ts";

test("unconfigured Better Auth fails closed", async () => {
  const env = {};
  const res = await worker.fetch(new Request("https://api.example/v1/workspaces", {
    headers: { "Cf-Access-Jwt-Assertion": "untrusted" },
  }), env);
  assert.equal(res.status, 401);
  assert.equal((await res.json()).reason_code, "AUTH_REQUIRED");
});

test("auth routes require configuration and mutations require a trusted origin", async () => {
  const unconfigured = await worker.fetch(new Request("https://api.example/api/auth/sign-in/email"), {});
  assert.equal(unconfigured.status, 503);
  const denied = await worker.fetch(new Request("https://api.example/v1/workspaces", { method: "POST" }), {});
  assert.equal(denied.status, 403);
});

test("health explicitly reports incomplete migration", async () => {
  const res = await worker.fetch(new Request("https://api.example/health"), {});
  assert.equal(res.status, 200);
  assert.equal((await res.json()).migration, "incomplete");
});
