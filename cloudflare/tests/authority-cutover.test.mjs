import test from "node:test";
import assert from "node:assert/strict";
import worker from "../src/index.ts";

function makeFakeD1(tracker) {
  const mkStmt = (sql) => ({
    sql,
    bind() { return this; },
    async first() { tracker.calls.push(sql); return null; },
    async all() { tracker.calls.push(sql); return { results: [] }; },
    async run() { tracker.calls.push(sql); return { success: true }; },
  });
  return {
    prepare: (sql) => mkStmt(sql),
    async batch(stmts) {
      for (const s of stmts) tracker.calls.push(s.sql);
      return stmts.map(() => ({ results: [] }));
    },
  };
}

function makeFakeEnv(extra = {}, tracker = { calls: [] }) {
  return {
    DB: makeFakeD1(tracker),
    BETTER_AUTH_SECRET: "x".repeat(40),
    ...extra,
  };
}

test("AUTHORITY_MODE=python rejects incomplete bridge config with 503 instead of falling back to D1", async () => {
  const tracker = { calls: [] };
  const env = makeFakeEnv({
    AUTHORITY_MODE: "python",
    PYTHON_API_ORIGIN: "https://api.axiara.example",
    // Missing BRIDGE_ASSERTION_SECRET and BRIDGE_ACTIVE_KID!
  }, tracker);

  // Even /health must not pretend migration is complete or allow D1 fallback on protected routes
  const res = await worker.fetch(new Request("https://api.example/health"), env);
  assert.equal(res.status, 503);
  assert.equal((await res.json()).reason_code, "BACKEND_BRIDGE_INCOMPLETE");
  assert.equal(tracker.calls.length, 0);
});

test("partial bridge env vars without AUTHORITY_MODE fail closed with 503", async () => {
  const tracker = { calls: [] };
  const env = makeFakeEnv({
    PYTHON_API_ORIGIN: "https://api.axiara.example",
    // Missing secret and kid
  }, tracker);

  const res = await worker.fetch(new Request("https://api.example/health"), env);
  assert.equal(res.status, 503);
  assert.equal((await res.json()).reason_code, "BACKEND_BRIDGE_INCOMPLETE");
});

test("invalid AUTHORITY_MODE fails closed with 503", async () => {
  const res = await worker.fetch(
    new Request("https://api.example/health"),
    makeFakeEnv({ AUTHORITY_MODE: "split-brain" }),
  );
  assert.equal(res.status, 503);
  assert.equal((await res.json()).reason_code, "INVALID_AUTHORITY_MODE");
});

test("python-bridge routes ALL user-journey paths including workspaces, ask, conversations, policy, settings", async () => {
  const { shouldBridgePath, resolveAuthorityMode } = await import("../src/python-bridge.ts");
  assert.equal(typeof resolveAuthorityMode, "function");
  assert.equal(
    resolveAuthorityMode({
      AUTHORITY_MODE: "python",
      PYTHON_API_ORIGIN: "https://api.axiara.example",
      BRIDGE_ASSERTION_SECRET: "s".repeat(40),
      BRIDGE_ACTIVE_KID: "k1",
    }),
    "python",
  );
  for (const path of [
    "/v1/workspaces",
    "/v1/workspaces/w1/memberships",
    "/v1/workspaces/w1/memberships/u2",
    "/v1/workspaces/w1/transfer-owner",
    "/v1/ask",
    "/v1/conversations",
    "/v1/conversations/c1",
    "/v1/privacy/policy",
    "/v1/privacy/preview",
    "/v1/privacy/decisions",
    "/v1/settings",
    "/v1/llm/config",
    "/v1/storage/check",
    "/v1/contracts",
    "/v1/runs",
    "/v1/runs/r1/events",
    "/v1/claims/c1/evidence",
    "/v1/artifacts/a1/download",
    "/v1/sources",
    "/v1/snapshots/s1",
    "/v1/audit-events",
    "/v1/meta",
  ]) {
    assert.equal(shouldBridgePath(path, "python"), true, `expected python mode to bridge ${path}`);
  }
  assert.equal(shouldBridgePath("/v1/auth/me", "python"), false);
  assert.equal(shouldBridgePath("/health", "python"), false);
});

test("python-bridge assertion binds HTTP method, path+query, workspace ID, and SHA-256 body digest", async () => {
  const { forwardToPythonApi, verifyBridgeAssertion } = await import("../src/python-bridge.ts");
  const secret = "b".repeat(40);
  let capturedHeaders = null;
  const body = JSON.stringify({ prompt: "Verify x = 1" });
  const req = new Request("https://api.example/v1/ask?mode=sync", {
    method: "POST",
    headers: {
      "Content-Type": "application/json",
      "X-Workspace-Id": "11111111-1111-1111-1111-111111111111",
      Accept: "application/json",
      Authorization: "Bearer evil",
      Cookie: "better-auth.session_token=secret",
    },
    body,
  });
  const resp = await forwardToPythonApi(
    req,
    {
      AUTHORITY_MODE: "python",
      PYTHON_API_ORIGIN: "https://python.axiara.example",
      BRIDGE_ASSERTION_SECRET: secret,
      BRIDGE_ACTIVE_KID: "k1",
    },
    { id: "user-123", email: "u@example.test" },
    async (_url, init) => {
      capturedHeaders = new Headers(init.headers);
      return Response.json({ ok: true });
    },
  );
  assert.equal(resp.status, 200);
  assert.equal(capturedHeaders.get("Accept"), "application/json");
  assert.equal(capturedHeaders.get("Authorization"), null);
  assert.equal(capturedHeaders.get("Cookie"), null);
  const digestBytes = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(body)));
  const expectedSha = Array.from(digestBytes, (b) => b.toString(16).padStart(2, "0")).join("");

  const ok = await verifyBridgeAssertion({
    token: capturedHeaders.get("X-Axiara-Assertion"),
    keyring: { k1: secret },
    expectedMethod: "POST",
    expectedPath: "/v1/ask?mode=sync",
    expectedWorkspaceId: "11111111-1111-1111-1111-111111111111",
    expectedBodySha256: expectedSha,
  });
  assert.equal(ok.ok, true);

  const wrongMethod = await verifyBridgeAssertion({
    token: capturedHeaders.get("X-Axiara-Assertion"),
    keyring: { k1: secret },
    expectedMethod: "GET",
    expectedPath: "/v1/ask?mode=sync",
    expectedWorkspaceId: "11111111-1111-1111-1111-111111111111",
    expectedBodySha256: expectedSha,
  });
  assert.equal(wrongMethod.ok, false);

  const wrongBody = await verifyBridgeAssertion({
    token: capturedHeaders.get("X-Axiara-Assertion"),
    keyring: { k1: secret },
    expectedMethod: "POST",
    expectedPath: "/v1/ask?mode=sync",
    expectedWorkspaceId: "11111111-1111-1111-1111-111111111111",
    expectedBodySha256: "0".repeat(64),
  });
  assert.equal(wrongBody.ok, false);
  // auth_time MUST NOT be auto-populated from assertion iat!
  assert.equal(ok.authTimeSeconds, undefined);
});

test("in python mode, Worker forwards /v1/workspaces and /v1/ask without touching D1 membership or tables", async () => {
  const { handleWorkerRequest } = await import("../src/index.ts");
  const { verifyBridgeAssertion } = await import("../src/python-bridge.ts");
  const tracker = { calls: [] };
  const secret = "c".repeat(40);
  const env = makeFakeEnv({
    AUTHORITY_MODE: "python",
    PYTHON_API_ORIGIN: "https://python.axiara.example",
    BRIDGE_ASSERTION_SECRET: secret,
    BRIDGE_ACTIVE_KID: "k1",
  }, tracker);

  const forwarded = [];
  const fakeFetch = async (url, init) => {
    forwarded.push({ url: String(url), method: init?.method, headers: new Headers(init?.headers) });
    return Response.json({ ok: true, workspaces: [{ id: "pg-ws-1" }] });
  };
  const fakeIdentity = async () => ({ id: "user-pg-1", email: "alice@example.test" });

  // 1. /v1/workspaces GET (no X-Workspace-Id required)
  const rWs = await handleWorkerRequest(
    new Request("https://api.example/v1/workspaces", { method: "GET" }),
    env,
    undefined,
    { identityFn: fakeIdentity, fetcher: fakeFetch },
  );
  assert.equal(rWs.status, 200);
  assert.equal(rWs.headers.get("X-Axiara-Authority"), "python-api");

  // 2. /v1/workspaces POST
  const rWsPost = await handleWorkerRequest(
    new Request("https://api.example/v1/workspaces", {
      method: "POST",
      headers: { Origin: "https://axiara-workspace.pages.dev", "Content-Type": "application/json" },
      body: JSON.stringify({ slug: "new-pg-ws", name: "PG WS" }),
    }),
    env,
    undefined,
    { identityFn: fakeIdentity, fetcher: fakeFetch },
  );
  assert.equal(rWsPost.status, 200);

  // 3. /v1/ask, /v1/conversations, /v1/privacy/policy, /v1/privacy/decisions, /v1/settings
  for (const path of ["/v1/ask", "/v1/conversations", "/v1/privacy/policy", "/v1/privacy/decisions", "/v1/settings"]) {
    const r = await handleWorkerRequest(
      new Request(`https://api.example${path}`, {
        method: path === "/v1/ask" ? "POST" : "GET",
        headers: {
          Origin: "https://axiara-workspace.pages.dev",
          "X-Workspace-Id": "11111111-1111-1111-1111-111111111111",
          ...(path === "/v1/ask" ? { "Content-Type": "application/json" } : {}),
        },
        body: path === "/v1/ask" ? JSON.stringify({ prompt: "Verify x = 1" }) : undefined,
      }),
      env,
      undefined,
      { identityFn: fakeIdentity, fetcher: fakeFetch },
    );
    assert.equal(r.status, 200, `expected 200 for ${path}`);
    assert.equal(r.headers.get("X-Axiara-Authority"), "python-api");
  }

  // 4. Every forwarded call carries a valid bound service assertion
  assert.equal(forwarded.length, 7);
  const check0 = await verifyBridgeAssertion({
    token: forwarded[0].headers.get("X-Axiara-Assertion"),
    keyring: { k1: secret },
    expectedMethod: "GET",
    expectedPath: "/v1/workspaces",
    expectedWorkspaceId: "",
  });
  assert.equal(check0.ok, true);

  // 5. Legacy namespace is explicitly retired in python mode
  const rLegacy = await handleWorkerRequest(
    new Request("https://api.example/v1/legacy/runs", { method: "GET" }),
    env,
    undefined,
    { identityFn: fakeIdentity, fetcher: fakeFetch },
  );
  assert.equal(rLegacy.status, 410);
  assert.equal((await rLegacy.json()).reason_code, "LEGACY_ROUTE_RETIRED");

  // 6. ZERO D1 queries executed across the entire python-mode journey!
  assert.equal(tracker.calls.length, 0);

  // 7. /health and /ready accurately reflect python authority mode
  const health = await handleWorkerRequest(new Request("https://api.example/health"), env, undefined, { fetcher: fakeFetch });
  assert.equal(health.status, 200);
  const healthBody = await health.json();
  assert.equal(healthBody.authority_mode, "python");
  assert.equal(healthBody.bridge_configured, true);

  const ready = await handleWorkerRequest(
    new Request("https://api.example/ready"),
    env,
    undefined,
    { fetcher: async () => Response.json({ status: "ready", database: "ok" }, { status: 200 }) },
  );
  assert.equal(ready.status, 200);
  assert.equal((await ready.json()).authority_mode, "python");
});
