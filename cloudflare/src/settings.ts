import { ALLOWED_MODELS, configured, resolveWorkspaceModel, type AllowedModel, type LlmEnv } from "./llm.ts";

const headers = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const reply = (data: unknown, status = 200) => Response.json(data, { status, headers });

type WorkspaceRow = { id: string; slug: string; name: string; created_at: string };
type PolicyRow = {
  version: number;
  allow_external_inference: number;
  allow_public_chat: number;
  allowed_classifications: string;
  allow_exact_math_coefficients: number;
  allow_abstract_sql_schema: number;
  retention_days: number;
};

async function safeCount(db: D1Database, sql: string, ...binds: unknown[]): Promise<number> {
  try {
    const row = await db.prepare(sql).bind(...binds).first<{ n: number }>();
    return Number(row?.n ?? 0);
  } catch {
    return 0;
  }
}

export async function handleSettings(
  request: Request,
  db: D1Database,
  tenant: string,
  userId: string,
  role: string,
  env: LlmEnv,
  readJson: (req: Request, limit?: number) => Promise<unknown>,
): Promise<Response | null> {
  const path = new URL(request.url).pathname;
  if (path !== "/v1/settings") return null;

  if (request.method === "GET") {
    const ws = await db
      .prepare("SELECT id,slug,name,created_at FROM workspaces WHERE id=?")
      .bind(tenant)
      .first<WorkspaceRow>();
    if (!ws) return reply({ reason_code: "WORKSPACE_NOT_FOUND" }, 404);

    const activeModel = await resolveWorkspaceModel(db, tenant, env);
    const policy = await db
      .prepare(
        "SELECT version,allow_external_inference,allow_public_chat,allowed_classifications,allow_exact_math_coefficients,allow_abstract_sql_schema,retention_days FROM privacy_policies WHERE tenant_id=? ORDER BY version DESC LIMIT 1",
      )
      .bind(tenant)
      .first<PolicyRow>();

    const [conversations, runs, decisions24h, redactions24h] = await Promise.all([
      safeCount(db, "SELECT COUNT(*) AS n FROM conversations WHERE tenant_id=? AND user_id=?", tenant, userId),
      safeCount(db, "SELECT COUNT(*) AS n FROM verification_runs WHERE tenant_id=?", tenant),
      safeCount(
        db,
        "SELECT COUNT(*) AS n FROM privacy_decisions WHERE tenant_id=? AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 day')",
        tenant,
      ),
      safeCount(
        db,
        "SELECT COUNT(*) AS n FROM privacy_decisions WHERE tenant_id=? AND decision='ALLOW_FILTERED_CHAT' AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 day')",
        tenant,
      ),
    ]);

    let allowedClasses: string[] = [];
    if (policy) {
      try {
        const parsed = JSON.parse(policy.allowed_classifications);
        if (Array.isArray(parsed)) allowedClasses = parsed.map(String);
      } catch {
        allowedClasses = [];
      }
    }

    const isViewer = role === "viewer";
    return reply({
      workspace: { id: ws.id, slug: ws.slug, name: ws.name, role, created_at: ws.created_at },
      llm: {
        provider: "deepseek",
        configured: configured(env),
        model: activeModel,
        available_models: ALLOWED_MODELS,
      },
      shield: policy
        ? isViewer
          ? {
              policy_version: policy.version,
              allow_external_inference: Boolean(policy.allow_external_inference),
              allow_public_chat: Boolean(policy.allow_public_chat),
            }
          : {
              policy_version: policy.version,
              allow_external_inference: Boolean(policy.allow_external_inference),
              allow_public_chat: Boolean(policy.allow_public_chat),
              allow_exact_math_coefficients: Boolean(policy.allow_exact_math_coefficients),
              allow_abstract_sql_schema: Boolean(policy.allow_abstract_sql_schema),
              allowed_classifications: allowedClasses,
              retention_days: policy.retention_days,
            }
        : null,
      usage: {
        conversations,
        runs,
        decisions_24h: decisions24h,
        redactions_24h: redactions24h,
      },
    });
  }

  if (request.method === "PATCH") {
    if (!["owner", "admin"].includes(role)) {
      return reply({ reason_code: "ACCESS_DENIED" }, 403);
    }
    let body: Record<string, unknown>;
    try {
      body = (await readJson(request, 4096)) as Record<string, unknown>;
    } catch {
      return reply({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400);
    }
    if (!body || typeof body !== "object" || Array.isArray(body)) {
      return reply({ reason_code: "INVALID_SETTINGS" }, 422);
    }

    const hasName = "name" in body && body.name !== undefined;
    const hasModel = "llm_model" in body && body.llm_model !== undefined;
    if (!hasName && !hasModel) {
      return reply({ reason_code: "INVALID_SETTINGS" }, 422);
    }

    let nextName: string | undefined;
    if (hasName) {
      if (typeof body.name !== "string" || !body.name.trim() || body.name.trim().length > 256) {
        return reply({ reason_code: "INVALID_WORKSPACE_NAME" }, 422);
      }
      nextName = body.name.trim();
    }

    let nextModel: AllowedModel | undefined;
    if (hasModel) {
      if (typeof body.llm_model !== "string" || !(ALLOWED_MODELS as readonly string[]).includes(body.llm_model)) {
        return reply({ reason_code: "INVALID_MODEL" }, 422);
      }
      nextModel = body.llm_model as AllowedModel;
    }

    const now = new Date().toISOString();
    const stmts: D1PreparedStatement[] = [];
    if (nextName !== undefined) {
      stmts.push(db.prepare("UPDATE workspaces SET name=? WHERE id=?").bind(nextName, tenant));
    }
    if (nextModel !== undefined) {
      stmts.push(
        db
          .prepare(
            `INSERT INTO workspace_settings(tenant_id,llm_model,updated_by,updated_at)
             VALUES (?,?,?,?)
             ON CONFLICT(tenant_id) DO UPDATE SET
               llm_model=excluded.llm_model,
               updated_by=excluded.updated_by,
               updated_at=excluded.updated_at`,
          )
          .bind(tenant, nextModel, userId, now),
      );
    }
    stmts.push(
      db
        .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'workspace.settings_updated',?,?)")
        .bind(crypto.randomUUID(), tenant, userId, tenant, now),
    );
    await db.batch(stmts);

    const ws = await db
      .prepare("SELECT id,slug,name,created_at FROM workspaces WHERE id=?")
      .bind(tenant)
      .first<WorkspaceRow>();
    const activeModel = await resolveWorkspaceModel(db, tenant, env);
    return reply({
      workspace: ws ? { ...ws, role } : { id: tenant, role, name: nextName ?? "" },
      llm: {
        provider: "deepseek",
        configured: configured(env),
        model: activeModel,
        available_models: ALLOWED_MODELS,
      },
    });
  }

  return reply({ reason_code: "METHOD_NOT_ALLOWED" }, 405);
}
