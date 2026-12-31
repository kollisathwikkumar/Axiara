import { createAsk, readRuns, readPrivacyAndAudit, exportRun, downloadExport } from "./runs.ts";
import { handleConversations } from "./conversations.ts";
import { handleSettings } from "./settings.ts";
import {
  checkBridgeHealth,
  forwardToPythonApi,
  shouldBridgePath,
  type BridgeEnv,
} from "./python-bridge.ts";
import { allowedOrigin, createAuth, handleAuth, type AuthEnv } from "./auth.ts";
import { configured, resolveWorkspaceModel, type LlmEnv } from "./llm.ts";
import { type B2Env } from "./objects.ts";
import { checkB2 } from "./storage-check.ts";

interface Env extends AuthEnv, LlmEnv, B2Env, BridgeEnv {}

const roles = new Set(["owner", "admin", "reviewer", "analyst", "viewer"]);

function json(value: unknown, status = 200, extraHeaders?: Record<string, string>): Response {
  return Response.json(value, {
    status,
    headers: {
      "Cache-Control": "no-store",
      "X-Content-Type-Options": "nosniff",
      "X-Frame-Options": "DENY",
      "Content-Security-Policy": "default-src 'none'; frame-ancestors 'none'",
      "Referrer-Policy": "no-referrer",
      ...(extraHeaders ?? {}),
    },
  });
}

interface VerifiedIdentity {
  id: string;
  email?: string;
  /** Genuine user password/OAuth authentication unix timestamp (from session.createdAt, NOT updatedAt/now). */
  authTimeSeconds?: number;
}

async function identity(request: Request, env: Env): Promise<VerifiedIdentity | null> {
  if (!request.headers.get("Cookie")) return null;
  try {
    const auth = createAuth(env);
    if (!auth) return null;
    const session = await auth.api.getSession({ headers: request.headers });
    if (!session?.user.emailVerified) return null;
    const rawCreated = (session.session as { createdAt?: Date | string | number } | undefined)?.createdAt;
    let authTimeSeconds: number | undefined;
    if (rawCreated instanceof Date) {
      authTimeSeconds = Math.floor(rawCreated.getTime() / 1000);
    } else if (typeof rawCreated === "string") {
      const parsed = Date.parse(rawCreated);
      if (Number.isFinite(parsed)) authTimeSeconds = Math.floor(parsed / 1000);
    } else if (typeof rawCreated === "number" && Number.isFinite(rawCreated)) {
      authTimeSeconds = rawCreated > 1e12 ? Math.floor(rawCreated / 1000) : Math.floor(rawCreated);
    }
    return { id: session.user.id, email: session.user.email, authTimeSeconds };
  } catch {
    return null;
  }
}

async function readJson(request: Request, limit = 4096): Promise<unknown> {
  const reader = request.body?.getReader();
  if (!reader) throw new Error("EMPTY_BODY");
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > limit) {
      await reader.cancel();
      throw new Error("BODY_TOO_LARGE");
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) { bytes.set(chunk, offset); offset += chunk.byteLength; }
  return JSON.parse(new TextDecoder().decode(bytes));
}

export async function handleWorkerRequest(
  request: Request,
  env: Env,
  ctx?: ExecutionContext,
  deps?: {
    identityFn?: (request: Request, env: Env) => Promise<VerifiedIdentity | null>;
    fetcher?: typeof fetch;
    allowInsecureOriginForTest?: boolean;
  },
): Promise<Response> {
    const url = new URL(request.url);
    const bridgeHealth = checkBridgeHealth(env, { allowInsecureOriginForTest: deps?.allowInsecureOriginForTest });
    const fetcher = deps?.fetcher ?? fetch;

    if (url.pathname === "/health" && request.method === "GET") {
      if (!bridgeHealth.ok) {
        return json({ status: "error", reason_code: bridgeHealth.reason_code }, 503);
      }
      if (bridgeHealth.mode === "python") {
        return json({
          status: "ok",
          authority_mode: "python",
          migration: "python_authority",
          bridge_configured: true,
        });
      }
      return json({
        status: "ok",
        authority_mode: "edge_legacy",
        migration: "incomplete",
      });
    }
    if (url.pathname === "/ready" && request.method === "GET") {
      if (!bridgeHealth.ok) {
        return json({ status: "not_ready", reason_code: bridgeHealth.reason_code }, 503);
      }
      if (bridgeHealth.mode !== "python") {
        return json({ status: "not_ready", authority_mode: "edge_legacy", migration: "incomplete" }, 503);
      }
      try {
        const upstream = await fetcher(new URL("/readyz", env.PYTHON_API_ORIGIN!.trim()).toString(), {
          method: "GET",
          redirect: "error",
          signal: AbortSignal.timeout(5000),
        });
        const body = await upstream.json().catch(() => ({ status: "not_ready", reason_code: "UPSTREAM_INVALID_RESPONSE" }));
        return json({ authority_mode: "python", ...(body as Record<string, unknown>) }, upstream.status);
      } catch {
        return json({ status: "not_ready", authority_mode: "python", reason_code: "UPSTREAM_UNREACHABLE" }, 503);
      }
    }
    if (url.pathname.startsWith("/api/auth/")) {
      try { return await handleAuth(request, env, ctx); } catch { return json({ reason_code: "AUTH_FAILED" }, 500); }
    }
    // Fail closed immediately on incomplete or invalid authority/bridge config for all API routes.
    if (!bridgeHealth.ok) {
      return json({ reason_code: bridgeHealth.reason_code }, 503);
    }
    const mode = bridgeHealth.mode;

    if (!["GET", "HEAD", "OPTIONS"].includes(request.method) && !allowedOrigin(request.headers.get("Origin")))
      return json({ reason_code: "ORIGIN_DENIED" }, 403);
    const resolveIdentity = deps?.identityFn ?? identity;
    const user = await resolveIdentity(request, env);
    if (!user) return json({ reason_code: "AUTH_REQUIRED" }, 401);

    try {
      if (url.pathname === "/v1/auth/me" && request.method === "GET") {
        return json({ user_id: user.id, email: user.email ?? null, authority_mode: mode });
      }

      // Partition legacy D1 routes explicitly so they never mix with Python-authoritative IDs.
      if (url.pathname === "/v1/legacy" || url.pathname.startsWith("/v1/legacy/")) {
        return json({ reason_code: "LEGACY_ROUTE_RETIRED", authority: "edge-d1-legacy", read_only: true }, 410);
      }

      // SINGLE-AUTHORITY PYTHON MODE:
      // Every /v1/* route (workspaces, memberships, transfer-owner, ask, conversations, privacy,
      // settings, contracts, runs, events, claims, exports, artifacts, sources, snapshots, audit)
      // routes exclusively to Python FastAPI with signed short-lived service assertions.
      // D1 is NEVER consulted for workspace membership or protected data in this mode.
      if (mode === "python") {
        if (!shouldBridgePath(url.pathname, "python")) {
          return json({ reason_code: "NOT_FOUND" }, 404);
        }
        return await forwardToPythonApi(request, env, user, fetcher, {
          allowInsecureOriginForTest: deps?.allowInsecureOriginForTest,
        });
      }

      // EXPLICIT LEGACY EDGE MODE (D1-only; never dual-writes to Python).
      const legacyHeader = { "X-Axiara-Authority": "edge-d1-legacy" };
      if (url.pathname === "/v1/workspaces" && request.method === "GET") {
        const result = await env.DB.prepare(
          "SELECT w.id,w.slug,w.name,w.created_at,m.role FROM workspaces w JOIN memberships m ON m.tenant_id=w.id WHERE m.user_id=? ORDER BY w.created_at DESC",
        ).bind(user.id).all();
        return json({ workspaces: result.results }, 200, legacyHeader);
      }
      if (url.pathname === "/v1/workspaces" && request.method === "POST") {
        let body: { slug?: unknown; name?: unknown };
        try { body = await readJson(request) as typeof body; }
        catch { return json({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400, legacyHeader); }
        if (!body || typeof body.slug !== "string" || !/^[a-z0-9][a-z0-9-]{1,126}$/.test(body.slug)
          || typeof body.name !== "string" || !body.name.trim() || body.name.length > 256) {
          return json({ reason_code: "INVALID_WORKSPACE" }, 422, legacyHeader);
        }
        const id = crypto.randomUUID();
        const created = new Date().toISOString();
        await env.DB.batch([
          env.DB.prepare("INSERT INTO workspaces(id,slug,name,created_by,created_at) VALUES (?,?,?,?,?)")
            .bind(id, body.slug, body.name.trim(), user.id, created),
          env.DB.prepare("INSERT INTO memberships(tenant_id,user_id,email,role) VALUES (?,?,?,'owner')")
            .bind(id, user.id, user.email ?? null),
          env.DB.prepare("INSERT INTO privacy_policies(tenant_id,version,updated_by) VALUES (?,1,?)").bind(id, user.id),
          env.DB.prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id) VALUES (?,?,?,'workspace.created',?)")
            .bind(crypto.randomUUID(), id, user.id, id),
        ]);
        return json({ id, slug: body.slug, name: body.name.trim(), role: "owner", created_at: created }, 201, legacyHeader);
      }
      const tenant = request.headers.get("X-Workspace-Id");
      if (!tenant) return json({ reason_code: "WORKSPACE_REQUIRED" }, 400, legacyHeader);
      const member = await env.DB.prepare("SELECT role FROM memberships WHERE tenant_id=? AND user_id=?")
        .bind(tenant, user.id).first<{ role: string }>();
      if (!member || !roles.has(member.role)) return json({ reason_code: "ACCESS_DENIED" }, 403, legacyHeader);
      if (url.pathname === "/v1/storage/check" && request.method === "POST") {
        if (!["owner", "admin"].includes(member.role)) return json({ reason_code: "ACCESS_DENIED" }, 403);
        const reservation = await env.DB.prepare(
          `INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id)
           SELECT ?,?,?,'storage.check','b2' WHERE
           (SELECT COUNT(*) FROM audit_events WHERE tenant_id=? AND action='storage.check'
            AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 minute')) < 1
           AND (SELECT COUNT(*) FROM audit_events WHERE tenant_id=? AND action='storage.check'
            AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 day')) < 10 RETURNING id`,
        ).bind(crypto.randomUUID(), tenant, user.id, tenant, tenant).first();
        if (!reservation) return json({ reason_code: "RATE_LIMITED" }, 429);
        return checkB2(env, tenant);
      }
      if (url.pathname === "/v1/ask" && request.method === "POST") {
        if (member.role === "viewer") return json({ reason_code: "ACCESS_DENIED" }, 403);
        let body: unknown;
        try { body = await readJson(request, 96_000); }
        catch { return json({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400); }
        return await createAsk(env.DB, tenant, user.id, body, env);
      }
      if (url.pathname === "/v1/llm/config" && request.method === "GET") {
        if (!["owner", "admin"].includes(member.role)) return json({ reason_code: "ACCESS_DENIED" }, 403);
        return json({ provider:"deepseek", configured:configured(env), model:await resolveWorkspaceModel(env.DB, tenant, env) });
      }
      if (url.pathname === "/v1/settings") {
        const settingsResponse = await handleSettings(request, env.DB, tenant, user.id, member.role, env, readJson);
        if (settingsResponse) return settingsResponse;
      }
      if (url.pathname === "/v1/conversations" || url.pathname.startsWith("/v1/conversations/")) {
        if (request.method !== "GET" && member.role === "viewer") return json({ reason_code: "ACCESS_DENIED" }, 403);
        const convResponse = await handleConversations(request, env.DB, tenant, user.id, readJson);
        if (convResponse) return convResponse;
      }
      const runResponse = await readRuns(request, env.DB, tenant);
      if (runResponse) return runResponse;
      const auditResponse = await readPrivacyAndAudit(request, env.DB, tenant, member.role);
      if (auditResponse) return auditResponse;
      const exportPath = url.pathname.match(/^\/v1\/runs\/([^/]+)\/exports$/);
      if (exportPath && request.method === "POST") {
        if (member.role === "viewer") return json({ reason_code: "ACCESS_DENIED" }, 403);
        let body: { format?: unknown };
        try { body = await readJson(request) as typeof body; }
        catch { return json({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400); }
        return await exportRun(env.DB, tenant, user.id, exportPath[1], body?.format, env);
      }
      const downloadPath = url.pathname.match(/^\/v1\/exports\/([^/]+)\/download$/);
      if (downloadPath && request.method === "GET") return await downloadExport(env.DB, tenant, downloadPath[1], env);
      if (url.pathname === "/v1/privacy/policy") {
        if (request.method === "GET") {
          if (member.role === "viewer") return json({ reason_code: "ACCESS_DENIED" }, 403);
          const row = await env.DB.prepare("SELECT * FROM privacy_policies WHERE tenant_id=? ORDER BY version DESC LIMIT 1")
            .bind(tenant).first<Record<string, unknown>>();
          if (!row) return json({ reason_code: "POLICY_NOT_FOUND" }, 404);
          return json({ ...row,
            allowed_classifications: JSON.parse(String(row.allowed_classifications)),
            allow_external_inference: Boolean(row.allow_external_inference),
            allow_public_chat: Boolean(row.allow_public_chat),
            allow_exact_math_coefficients: Boolean(row.allow_exact_math_coefficients),
            allow_abstract_sql_schema: Boolean(row.allow_abstract_sql_schema),
          });
        }
        if (request.method === "PUT") {
          if (!["owner", "admin"].includes(member.role)) return json({ reason_code: "ACCESS_DENIED" }, 403);
          let body: Record<string, unknown>;
          try { body = await readJson(request) as typeof body; }
          catch { return json({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400); }
          const flags = ["allow_external_inference", "allow_public_chat", "allow_exact_math_coefficients", "allow_abstract_sql_schema"];
          if (!body || typeof body !== "object" || flags.some((k) => typeof body[k] !== "boolean")
            || !Array.isArray(body.allowed_classifications) || !body.allowed_classifications.length
            || body.allowed_classifications.some((x) => !["public", "internal"].includes(String(x)))
            || !Number.isInteger(body.retention_days) || Number(body.retention_days) < 1 || Number(body.retention_days) > 3650) {
            return json({ reason_code: "INVALID_POLICY" }, 422);
          }
          const results = await env.DB.batch([
            env.DB.prepare(`INSERT INTO privacy_policies
              (tenant_id,version,allow_external_inference,allow_public_chat,allowed_classifications,
               allow_exact_math_coefficients,allow_abstract_sql_schema,retention_days,updated_by)
              SELECT ?,COALESCE(MAX(version),0)+1,?,?,?,?,?,?,? FROM privacy_policies WHERE tenant_id=?`)
              .bind(tenant, Number(body.allow_external_inference), Number(body.allow_public_chat),
                JSON.stringify(body.allowed_classifications), Number(body.allow_exact_math_coefficients),
                Number(body.allow_abstract_sql_schema), Number(body.retention_days), user.id, tenant),
            env.DB.prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id) VALUES (?,?,?,'privacy_policy.updated',?)")
              .bind(crypto.randomUUID(), tenant, user.id, tenant),
            env.DB.prepare("SELECT MAX(version) AS version FROM privacy_policies WHERE tenant_id=?").bind(tenant),
          ]);
          return json({ ...body, version: (results[2].results[0] as { version: number }).version });
        }
      }
      // Unported verification endpoints must never manufacture a verdict.
      return json({ reason_code: "MIGRATION_NOT_COMPLETE" }, 501, legacyHeader);
    } catch {
      return json({ reason_code: "REQUEST_FAILED" }, 500);
    }
}

export default {
  async fetch(request: Request, env: Env, ctx?: ExecutionContext): Promise<Response> {
    return handleWorkerRequest(request, env, ctx);
  },
};
