import test from "node:test";
import assert from "node:assert/strict";
import { DatabaseSync } from "node:sqlite";
import { readFileSync, readdirSync } from "node:fs";
import { handleSettings } from "../src/settings.ts";
import { createAsk } from "../src/runs.ts";

function database() {
  const sql = new DatabaseSync(":memory:");
  for (const file of readdirSync(new URL("../migrations/", import.meta.url)).filter((f) => f.endsWith(".sql")).sort()) {
    sql.exec(readFileSync(new URL("../migrations/" + file, import.meta.url), "utf8"));
  }
  sql.exec("INSERT INTO workspaces(id,slug,name,created_by) VALUES ('w1','ws-one','Initial Name','u1');");
  sql.exec(
    "INSERT INTO privacy_policies(tenant_id,version,allow_external_inference,allow_public_chat,allowed_classifications,allow_exact_math_coefficients,retention_days,updated_by) VALUES ('w1',1,1,1,'[\"public\"]',1,90,'u1');",
  );
  const db = {
    prepare(query) {
      let args = [];
      const stmt = {
        bind(...values) { args = values; return stmt; },
        async first() { return sql.prepare(query).get(...args) ?? null; },
        async all() { return { results: sql.prepare(query).all(...args) }; },
        run() { return sql.prepare(query).run(...args); },
      };
      return stmt;
    },
    async batch(stmts) {
      sql.exec("BEGIN");
      try { const out = stmts.map((s) => s.run()); sql.exec("COMMIT"); return out; }
      catch (e) { sql.exec("ROLLBACK"); throw e; }
    },
  };
  return { db, sql, close: () => sql.close() };
}

const readJson = async (req) => JSON.parse(await req.text());

test("GET and PATCH /v1/settings persist workspace name, model switch, usage counts, and RBAC", async () => {
  const { db, sql, close } = database();
  const originalFetch = globalThis.fetch;
  let capturedModel = null;
  globalThis.fetch = async (_url, opts) => {
    capturedModel = JSON.parse(opts.body).model;
    return Response.json({ choices: [{ finish_reason: "stop", message: { content: "Hi" } }] });
  };
  const env = { DEEPSEEK_API_KEY: "test-key" };
  try {
    const getInitial = await (
      await handleSettings(new Request("https://api.example/v1/settings"), db, "w1", "u1", "owner", env, readJson)
    ).json();
    assert.equal(getInitial.workspace.name, "Initial Name");
    assert.equal(getInitial.llm.model, "deepseek-flash");
    assert.equal(getInitial.llm.configured, true);
    assert.equal(getInitial.shield.retention_days, 90);
    assert.equal(getInitial.usage.conversations, 0);

    // Non-admins cannot mutate settings
    const denied = await handleSettings(
      new Request("https://api.example/v1/settings", {
        method: "PATCH",
        body: JSON.stringify({ name: "Nope" }),
      }),
      db,
      "w1",
      "u2",
      "analyst",
      env,
      readJson,
    );
    assert.equal(denied.status, 403);

    // Invalid model rejected
    const badModel = await handleSettings(
      new Request("https://api.example/v1/settings", {
        method: "PATCH",
        body: JSON.stringify({ llm_model: "gpt-99" }),
      }),
      db,
      "w1",
      "u1",
      "owner",
      env,
      readJson,
    );
    assert.equal(badModel.status, 422);

    // Owner updates workspace name & model
    const updated = await (
      await handleSettings(
        new Request("https://api.example/v1/settings", {
          method: "PATCH",
          body: JSON.stringify({ name: "Research Lab", llm_model: "deepseek-v4-pro" }),
        }),
        db,
        "w1",
        "u1",
        "owner",
        env,
        readJson,
      )
    ).json();
    assert.equal(updated.workspace.name, "Research Lab");
    assert.equal(updated.llm.model, "deepseek-v4-pro");

    // Viewer sees minimal shield status without admin fields
    const viewerSettings = await (
      await handleSettings(new Request("https://api.example/v1/settings"), db, "w1", "u3", "viewer", env, readJson)
    ).json();
    assert.equal(viewerSettings.llm.model, "deepseek-v4-pro");
    assert.equal(viewerSettings.shield.allow_public_chat, true);
    assert.equal(viewerSettings.shield.retention_days, undefined);

    // Subsequent ask actually sends the workspace-selected model and updates usage counts
    const ask = await (
      await createAsk(
        db,
        "w1",
        "u1",
        { prompt: "Hello, email me at test@example.com", privacy_mode: "auto", classification: "public" },
        env,
      )
    ).json();
    assert.equal(ask.model, "deepseek-v4-pro");
    assert.equal(capturedModel, "deepseek-v4-pro");

    const after = await (
      await handleSettings(new Request("https://api.example/v1/settings"), db, "w1", "u1", "owner", env, readJson)
    ).json();
    assert.equal(after.usage.conversations, 1);
    assert.equal(after.usage.decisions_24h, 1);
    assert.equal(after.usage.redactions_24h, 1);

    const audit = sql.prepare("SELECT action FROM audit_events WHERE tenant_id='w1' AND action='workspace.settings_updated'").all();
    assert.equal(audit.length, 1);
  } finally {
    globalThis.fetch = originalFetch;
    close();
  }
});
