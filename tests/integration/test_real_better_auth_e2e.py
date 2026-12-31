"""Real Better Auth session E2E test (ZERO `identityFn` mock) against live uvicorn FastAPI + PG17 RLS.

Exercises:
- Real Better Auth invite registration (`POST /api/auth/register-invite`) issuing HttpOnly session cookie
- Real Better Auth `getSession` validation inside `handleWorkerRequest` (NO `identityFn` injected!)
- Real workspace creation, `/v1/ask`, run inspection, evidence (`signed_verified`) in PostgreSQL 17
- Genuine `auth_time` separation: backdating `"session".createdAt` (while leaving `updatedAt` fresh and
  minting a fresh bridge assertion `iat=now`) MUST fail `transfer-owner` with `401 REAUTH_REQUIRED`
- Real password reauthentication (`POST /api/auth/sign-in/email`) issuing a fresh session cookie MUST
  restore `transfer-owner` (`200`)
- Real session expiration (`"session".expiresAt` in the past) MUST fail closed with `401 AUTH_REQUIRED`
- Real logout (`POST /api/auth/sign-out`) MUST invalidate the session cookie immediately (`401 AUTH_REQUIRED`)

NOTE: Chromium / Playwright is not installed in this local environment; this tests the real Better Auth
cookie/session cryptographic flow over HTTP, NOT headless browser DOM rendering.
"""

from __future__ import annotations

import json
import os
import signal
import socket
import subprocess
import sys
import time
from pathlib import Path
from uuid import uuid4

import httpx


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


def test_real_better_auth_session_lifecycle_reauth_expiry_logout_and_pg_bridge(
    test_db_urls: tuple[str, str],
) -> None:
    _, app_url = test_db_urls
    port = _free_port()
    bridge_secret = "z" * 48
    bridge_kid = "ba-k1"
    bridge_issuer = "https://axiara-api.staging.test"
    bridge_aud = "axiara-python-api"

    env = {
        **os.environ,
        "AXIARA_ENV": "test",
        "AXIARA_AUTH_MODE": "bridge",
        "AXIARA_ENABLE_DEV_AUTH": "false",
        "AXIARA_DATABASE_URL": app_url,
        "AXIARA_BRIDGE_ISSUER": bridge_issuer,
        "AXIARA_BRIDGE_AUDIENCE": bridge_aud,
        "AXIARA_BRIDGE_ASSERTION_KEYS": json.dumps({bridge_kid: bridge_secret}),
        "AXIARA_BRIDGE_ACTIVE_KID": bridge_kid,
        "AXIARA_BRIDGE_REQUIRE_REQUEST_BINDING": "true",
        "AXIARA_REAUTH_MAX_AGE_SECONDS": "300",
        "AXIARA_OBJECT_STORE_DIR": os.environ["AXIARA_OBJECT_STORE_DIR"],
    }
    proc = subprocess.Popen(
        [sys.executable, "-m", "uvicorn", "axiara.api.app:app", "--host", "127.0.0.1", "--port", str(port)],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
    )
    try:
        origin = f"http://127.0.0.1:{port}"
        ready = False
        for _ in range(50):
            try:
                if httpx.get(f"{origin}/healthz", timeout=1.0).status_code == 200:
                    ready = True
                    break
            except httpx.HTTPError:
                time.sleep(0.1)
        assert ready, f"uvicorn failed to start: {proc.stderr.read() if proc.poll() is not None else 'timeout'}"

        slug = f"ba-{uuid4().hex[:6]}"
        owner_email = f"owner-{uuid4().hex[:6]}@example.test"
        member_email = f"member-{uuid4().hex[:6]}@example.test"
        password = f"StrongPass-{uuid4().hex[:8]}!"
        node_script = f"""
import assert from "node:assert/strict";
import {{ DatabaseSync }} from "node:sqlite";
import {{ readFileSync, readdirSync }} from "node:fs";
import {{ handleWorkerRequest }} from "./cloudflare/src/index.ts";

// Real SQLite-backed D1 shim running all actual Cloudflare migrations (Better Auth tables included)
const sqlite = new DatabaseSync(":memory:");
for (const file of readdirSync("./cloudflare/migrations").filter((f) => f.endsWith(".sql")).sort()) {{
  sqlite.exec(readFileSync(`./cloudflare/migrations/${{file}}`, "utf8"));
}}
const normalize = (v) => {{
  if (v instanceof Date) return v.toISOString();
  if (typeof v === "boolean") return v ? 1 : 0;
  return v ?? null;
}};
const makeDb = () => ({{
  async exec(query) {{
    sqlite.exec(query);
    return {{ count: 0, duration: 0 }};
  }},
  prepare(query) {{
    let args = [];
    const stmt = {{
      bind(...values) {{ args = values.map(normalize); return stmt; }},
      async first(col) {{
        const row = sqlite.prepare(query).get(...args) ?? null;
        return col && row ? row[col] : row;
      }},
      async all() {{ return {{ results: sqlite.prepare(query).all(...args), success: true, meta: {{ changes: 0, last_row_id: 0 }} }}; }},
      async run() {{
        const p = sqlite.prepare(query);
        if (/\\bRETURNING\\b|^\\s*(SELECT|PRAGMA|WITH)\\b/i.test(query)) {{
          const results = p.all(...args);
          return {{ success: true, results, meta: {{ changes: results.length, last_row_id: 0 }} }};
        }}
        const info = p.run(...args);
        return {{ success: true, results: [], meta: {{ changes: Number(info.changes ?? 0), last_row_id: Number(info.lastInsertRowid ?? 0) }} }};
      }},
    }};
    return stmt;
  }},
  async batch(stmts) {{
    sqlite.exec("BEGIN");
    try {{
      const out = [];
      for (const s of stmts) out.push(await s.run());
      sqlite.exec("COMMIT");
      return out;
    }} catch (e) {{
      sqlite.exec("ROLLBACK");
      throw e;
    }}
  }},
}});

import {{ randomBytes }} from "node:crypto";
const env = {{
  DB: makeDb(),
  BETTER_AUTH_SECRET: randomBytes(32).toString("hex"),
  AUTHORITY_MODE: "python",
  PYTHON_API_ORIGIN: "{origin}",
  BRIDGE_ASSERTION_SECRET: "{bridge_secret}",
  BRIDGE_ACTIVE_KID: "{bridge_kid}",
  BRIDGE_ISSUER: "{bridge_issuer}",
  BRIDGE_AUDIENCE: "{bridge_aud}",
}};

const sha256Hex = async (str) => {{
  const buf = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(str));
  return Array.from(new Uint8Array(buf), (b) => b.toString(16).padStart(2, "0")).join("");
}};

const cookieHeaderFrom = (res) => {{
  const setCookies = typeof res.headers.getSetCookie === "function"
    ? res.headers.getSetCookie()
    : [res.headers.get("Set-Cookie")].filter(Boolean);
  return setCookies.map((c) => c.split(";")[0]).join("; ");
}};

// Call handleWorkerRequest with NO identityFn mock — real Better Auth cookie validation!
const call = (path, method = "GET", {{ body, cookie, extraHeaders = {{}} }} = {{}}) =>
  handleWorkerRequest(
    new Request(`https://axiara-api.staging.test${{path}}`, {{
      method,
      headers: {{
        Origin: "https://axiara-workspace.pages.dev",
        ...(cookie ? {{ Cookie: cookie }} : {{}}),
        ...(body !== undefined ? {{ "Content-Type": "application/json" }} : {{}}),
        ...extraHeaders,
      }},
      body: body !== undefined ? JSON.stringify(body) : undefined,
    }}),
    env,
    undefined,
    {{ allowInsecureOriginForTest: true }}, // NO identityFn mock!
  );

// Seed two admin-issued invites for real Better Auth registration
const ownerInvite = "inv_owner_" + "a".repeat(40);
const memberInvite = "inv_member_" + "b".repeat(40);
sqlite.prepare("INSERT INTO auth_invites (token_hash, email, expires_at) VALUES (?, ?, ?)")
  .run(await sha256Hex(ownerInvite), "{owner_email}", Date.now() + 3600_000);
sqlite.prepare("INSERT INTO auth_invites (token_hash, email, expires_at) VALUES (?, ?, ?)")
  .run(await sha256Hex(memberInvite), "{member_email}", Date.now() + 3600_000);

// 1. Register both users through REAL Better Auth `/api/auth/register-invite`
const regOwner = await call("/api/auth/register-invite", "POST", {{
  body: {{ code: ownerInvite, name: "Real Owner", password: "{password}" }},
}});
assert.equal(regOwner.status, 200, await regOwner.clone().text());
let ownerCookie = cookieHeaderFrom(regOwner);
assert.ok(ownerCookie.includes("better-auth"), `Expected real Better Auth cookie, got: ${{ownerCookie}}`);

const regMember = await call("/api/auth/register-invite", "POST", {{
  body: {{ code: memberInvite, name: "Real Member", password: "{password}" }},
}});
assert.equal(regMember.status, 200, await regMember.clone().text());
const memberCookie = cookieHeaderFrom(regMember);

const ownerMe = await (await call("/v1/auth/me", "GET", {{ cookie: ownerCookie }})).json();
const memberMe = await (await call("/v1/auth/me", "GET", {{ cookie: memberCookie }})).json();
assert.ok(ownerMe.user_id && memberMe.user_id && ownerMe.user_id !== memberMe.user_id);

// 2. Verify NO cookie fails closed with 401
assert.equal((await call("/v1/workspaces")).status, 401);

// 3. Create workspace in PG17 -> Ask -> Inspect Evidence (`signed_verified`)
const wsRes = await call("/v1/workspaces", "POST", {{
  cookie: ownerCookie,
  body: {{ slug: "{slug}", name: "Real BA WS" }},
}});
assert.equal(wsRes.status, 201, await wsRes.clone().text());
const ws = await wsRes.json();
const wsHdr = {{ "X-Workspace-Id": ws.id }};

const askRes = await call("/v1/ask", "POST", {{
  cookie: ownerCookie,
  extraHeaders: wsHdr,
  body: {{ prompt: "Verify x = 4 with answer x = 4", private_mode: true }},
}});
assert.equal(askRes.status, 200, await askRes.clone().text());
const ask = await askRes.json();
assert.equal(ask.status, "PROVED_SCOPED");

const run = await (await call(`/v1/runs/${{ask.run_id}}`, "GET", {{ cookie: ownerCookie, extraHeaders: wsHdr }})).json();
const ev = await (await call(`/v1/claims/${{run.claims[0].id}}/evidence`, "GET", {{ cookie: ownerCookie, extraHeaders: wsHdr }})).json();
assert.equal(ev.evidence[0].signature_status, "signed_verified");

// Add member as admin
assert.equal((await call(`/v1/workspaces/${{ws.id}}/memberships`, "POST", {{
  cookie: ownerCookie,
  extraHeaders: wsHdr,
  body: {{ user_id: memberMe.user_id, email: "{member_email}", role: "admin" }},
}})).status, 201);

// 4. Simulate OLD Better Auth session: backdate session.createdAt by 15 min, keep updatedAt fresh!
// Even though Worker mints a fresh bridge assertion (iat=now), auth_time MUST stay stale -> 401 REAUTH_REQUIRED!
const staleIso = new Date(Date.now() - 15 * 60 * 1000).toISOString();
const freshIso = new Date().toISOString();
sqlite.prepare('UPDATE "session" SET createdAt = ?, updatedAt = ? WHERE userId = ?').run(staleIso, freshIso, ownerMe.user_id);

const staleTransfer = await call(`/v1/workspaces/${{ws.id}}/transfer-owner`, "POST", {{
  cookie: ownerCookie,
  extraHeaders: wsHdr,
  body: {{ new_owner_user_id: memberMe.user_id, confirm_slug: "{slug}", keep_previous_owner_role: "admin" }},
}});
assert.equal(staleTransfer.status, 401, `Stale Better Auth session MUST fail transfer-owner! Got ${{staleTransfer.status}} ${{await staleTransfer.clone().text()}}`);
assert.equal((await staleTransfer.json()).reason_code, "REAUTH_REQUIRED");

// 5. Genuine password reauthentication via REAL `/api/auth/sign-in/email` -> fresh session.createdAt -> 200!
const reauth = await call("/api/auth/sign-in/email", "POST", {{
  body: {{ email: "{owner_email}", password: "{password}" }},
}});
assert.equal(reauth.status, 200, await reauth.clone().text());
ownerCookie = cookieHeaderFrom(reauth);

const okTransfer = await call(`/v1/workspaces/${{ws.id}}/transfer-owner`, "POST", {{
  cookie: ownerCookie,
  extraHeaders: wsHdr,
  body: {{ new_owner_user_id: memberMe.user_id, confirm_slug: "{slug}", keep_previous_owner_role: "admin" }},
}});
assert.equal(okTransfer.status, 200, `Fresh reauth MUST allow transfer-owner! Got ${{okTransfer.status}} ${{await okTransfer.clone().text()}}`);
assert.equal((await okTransfer.json()).new_owner_user_id, memberMe.user_id);

// 6. Session expiration: backdate member's expiresAt into the past -> 401 AUTH_REQUIRED!
const expiredIso = new Date(Date.now() - 60 * 1000).toISOString();
sqlite.prepare('UPDATE "session" SET expiresAt = ? WHERE userId = ?').run(expiredIso, memberMe.user_id);
assert.equal((await call("/v1/workspaces", "GET", {{ cookie: memberCookie }})).status, 401);

// 7. Logout via REAL `/api/auth/sign-out` -> old owner cookie immediately returns 401!
const signOut = await call("/api/auth/sign-out", "POST", {{ cookie: ownerCookie, body: {{}} }});
assert.equal(signOut.status, 200, await signOut.clone().text());
assert.equal((await call("/v1/workspaces", "GET", {{ cookie: ownerCookie }})).status, 401);

// 8. Verify zero D1 verification runs were created
const d1Runs = sqlite.prepare("SELECT COUNT(*) AS n FROM verification_runs").get().n;
assert.equal(Number(d1Runs), 0);

console.log("REAL_BETTER_AUTH_E2E_OK");
"""
        node_res = subprocess.run(
            ["node", "--input-type=module", "-e", node_script],
            cwd=str(Path(__file__).resolve().parents[2]),
            capture_output=True,
            text=True,
            timeout=60,
            check=False,
        )
        assert node_res.returncode == 0, f"Real Better Auth E2E failed:\nSTDOUT:{node_res.stdout}\nSTDERR:{node_res.stderr}"
        assert "REAL_BETTER_AUTH_E2E_OK" in node_res.stdout
    finally:
        proc.send_signal(signal.SIGTERM)
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()
