// Tenant- and user-scoped persistent conversation threads (ChatGPT/Claude style) backed by D1.

const headers = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const reply = (data: unknown, status = 200) => Response.json(data, { status, headers });
const UUID_RE = /^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$/i;

export function titleFromPrompt(prompt: string): string {
  const cleaned = prompt.replace(/\s+/g, " ").trim();
  if (!cleaned) return "New conversation";
  const chars = Array.from(cleaned);
  if (chars.length <= 64) return chars.join("");
  return chars.slice(0, 63).join("").trimEnd() + "…";
}

type ConversationListRow = {
  id: string;
  title: string;
  created_at: string;
  updated_at: string;
  message_count: number;
  last_prompt: string | null;
  last_response_json: string | null;
};

type ConversationRow = {
  id: string;
  tenant_id: string;
  user_id: string;
  title: string;
  created_at: string;
  updated_at: string;
};

type MessageRow = {
  id: string;
  seq: number;
  prompt: string;
  attachment_name: string | null;
  run_id: string | null;
  response_json: string;
  created_at: string;
};

function extractStatus(responseJson: string | null): string | null {
  if (!responseJson) return null;
  try {
    const parsed = JSON.parse(responseJson) as Record<string, unknown>;
    if (typeof parsed.status === "string") return parsed.status;
    if (parsed.outcome === "chat") return "CHAT";
    if (parsed.outcome === "needs_clarification") return "NEEDS_CLARIFICATION";
    return null;
  } catch {
    return null;
  }
}

export async function loadConversationHistory(
  db: D1Database | null,
  tenant: string,
  user: string,
  conversationId: string,
  maxTurns = 4,
): Promise<Array<{ role: "user" | "assistant"; content: string }>> {
  if (!db) return [];
  const conv = await db
    .prepare("SELECT id FROM conversations WHERE id=? AND tenant_id=? AND user_id=?")
    .bind(conversationId, tenant, user)
    .first<{ id: string }>();
  if (!conv) return [];
  const rows = await db
    .prepare(
      "SELECT prompt,response_json FROM conversation_messages WHERE conversation_id=? AND tenant_id=? ORDER BY seq DESC LIMIT ?",
    )
    .bind(conversationId, tenant, maxTurns)
    .all<{ prompt: string; response_json: string }>();
  const clamp = (s: string) => Array.from(s).slice(0, 4000).join("").slice(0, 4000).replace(/[\uD800-\uDBFF]$/, "");
  const out: Array<{ role: "user" | "assistant"; content: string }> = [];
  for (const row of [...rows.results].reverse()) {
    let parsed: Record<string, unknown> = {};
    try {
      parsed = JSON.parse(row.response_json) as Record<string, unknown>;
    } catch {
      parsed = {};
    }
    const privacy = parsed.privacy as Record<string, unknown> | undefined;
    if (privacy?.decision === "SHIELD_DENIED") continue;
    const prompt = clamp(row.prompt.trim());
    const headline = typeof parsed.headline === "string" ? parsed.headline.trim() : "";
    const summary = typeof parsed.summary === "string" ? parsed.summary.trim() : "";
    const assistant = clamp(headline ? `${headline}\n${summary}` : summary);
    if (prompt) out.push({ role: "user", content: prompt });
    if (assistant) out.push({ role: "assistant", content: assistant });
  }
  return out;
}

export async function ensureConversationForAsk(
  db: D1Database | null,
  tenant: string,
  user: string,
  requestedId: unknown,
  prompt: string,
): Promise<
  | { ok: true; conversationId: string | null; conversationTitle: string | null; created: boolean }
  | { ok: false; response: Response }
> {
  if (requestedId != null && (typeof requestedId !== "string" || !UUID_RE.test(requestedId))) {
    return { ok: false, response: reply({ reason_code: "INVALID_CONVERSATION_ID" }, 422) };
  }
  if (!db) {
    return { ok: true, conversationId: null, conversationTitle: null, created: false };
  }
  if (typeof requestedId === "string") {
    const existing = await db
      .prepare("SELECT id,title FROM conversations WHERE id=? AND tenant_id=? AND user_id=?")
      .bind(requestedId, tenant, user)
      .first<{ id: string; title: string }>();
    if (!existing) {
      return { ok: false, response: reply({ reason_code: "CONVERSATION_NOT_FOUND" }, 404) };
    }
    return { ok: true, conversationId: existing.id, conversationTitle: existing.title, created: false };
  }
  return { ok: true, conversationId: crypto.randomUUID(), conversationTitle: titleFromPrompt(prompt), created: true };
}

export async function saveConversationTurn(
  db: D1Database | null,
  args: {
    tenant: string;
    user: string;
    conversationId: string | null;
    conversationTitle: string | null;
    created: boolean;
    prompt: string;
    attachmentName: string | null;
    responseBody: Record<string, unknown>;
  },
): Promise<{ conversation_id?: string; conversation_title?: string; message_id?: string }> {
  const { db: _ignore, ...rest } = { db, ...args };
  void _ignore;
  if (!db || !rest.conversationId || !rest.conversationTitle) return {};

  const now = new Date().toISOString();
  const messageId = crypto.randomUUID();
  const runId = typeof rest.responseBody.run_id === "string" ? rest.responseBody.run_id : null;
  const enrichedBody = {
    ...rest.responseBody,
    conversation_id: rest.conversationId,
    conversation_title: rest.conversationTitle,
    message_id: messageId,
  };
  const serialized = JSON.stringify(enrichedBody);

  const stmts: D1PreparedStatement[] = [];
  if (rest.created) {
    stmts.push(
      db
        .prepare("INSERT INTO conversations(id,tenant_id,user_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?)")
        .bind(rest.conversationId, rest.tenant, rest.user, rest.conversationTitle, now, now),
    );
    stmts.push(
      db
        .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'conversation.created',?,?)")
        .bind(crypto.randomUUID(), rest.tenant, rest.user, rest.conversationId, now),
    );
  } else {
    stmts.push(
      db
        .prepare("UPDATE conversations SET updated_at=? WHERE id=? AND tenant_id=? AND user_id=?")
        .bind(now, rest.conversationId, rest.tenant, rest.user),
    );
  }
  stmts.push(
    db
      .prepare(
        `INSERT INTO conversation_messages(id,tenant_id,conversation_id,seq,prompt,attachment_name,run_id,response_json,created_at)
         SELECT ?,?,?,COALESCE(MAX(seq),0)+1,?,?,?,?,?
         FROM conversation_messages WHERE conversation_id=? AND tenant_id=?`,
      )
      .bind(
        messageId,
        rest.tenant,
        rest.conversationId,
        rest.prompt,
        rest.attachmentName,
        runId,
        serialized,
        now,
        rest.conversationId,
        rest.tenant,
      ),
  );
  await db.batch(stmts);
  return {
    conversation_id: rest.conversationId,
    conversation_title: rest.conversationTitle,
    message_id: messageId,
  };
}

export async function handleConversations(
  request: Request,
  db: D1Database,
  tenant: string,
  user: string,
  readJsonBody: (req: Request, limit?: number) => Promise<unknown>,
): Promise<Response | null> {
  const path = new URL(request.url).pathname;

  if (path === "/v1/conversations") {
    if (request.method === "GET") {
      const rows = await db
        .prepare(
          `SELECT c.id, c.title, c.created_at, c.updated_at,
                  (SELECT COUNT(*) FROM conversation_messages m WHERE m.conversation_id=c.id AND m.tenant_id=c.tenant_id) AS message_count,
                  (SELECT m.prompt FROM conversation_messages m WHERE m.conversation_id=c.id AND m.tenant_id=c.tenant_id ORDER BY m.seq DESC LIMIT 1) AS last_prompt,
                  (SELECT m.response_json FROM conversation_messages m WHERE m.conversation_id=c.id AND m.tenant_id=c.tenant_id ORDER BY m.seq DESC LIMIT 1) AS last_response_json
           FROM conversations c
           WHERE c.tenant_id=? AND c.user_id=?
           ORDER BY c.updated_at DESC
           LIMIT 100`,
        )
        .bind(tenant, user)
        .all<ConversationListRow>();
      return reply({
        conversations: rows.results.map((r) => ({
          id: r.id,
          title: r.title,
          message_count: Number(r.message_count ?? 0),
          last_status: extractStatus(r.last_response_json),
          last_preview: r.last_prompt ? titleFromPrompt(r.last_prompt) : "",
          created_at: r.created_at,
          updated_at: r.updated_at,
        })),
      });
    }
    if (request.method === "POST") {
      let body: Record<string, unknown> = {};
      try {
        const parsed = await readJsonBody(request, 2048);
        if (parsed && typeof parsed === "object" && !Array.isArray(parsed)) {
          body = parsed as Record<string, unknown>;
        }
      } catch {
        return reply({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400);
      }
      const rawTitle = typeof body.title === "string" ? body.title.trim() : "";
      const title = rawTitle ? titleFromPrompt(rawTitle) : "New conversation";
      const id = crypto.randomUUID();
      const now = new Date().toISOString();
      await db.batch([
        db
          .prepare("INSERT INTO conversations(id,tenant_id,user_id,title,created_at,updated_at) VALUES (?,?,?,?,?,?)")
          .bind(id, tenant, user, title, now, now),
        db
          .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'conversation.created',?,?)")
          .bind(crypto.randomUUID(), tenant, user, id, now),
      ]);
      return reply({ id, title, message_count: 0, last_status: null, last_preview: "", created_at: now, updated_at: now }, 201);
    }
    return null;
  }

  const itemMatch = path.match(/^\/v1\/conversations\/([^/]+)$/);
  if (!itemMatch) return null;
  const convId = itemMatch[1];
  if (!UUID_RE.test(convId)) return reply({ reason_code: "NOT_FOUND" }, 404);

  if (request.method === "GET") {
    const conv = await db
      .prepare("SELECT * FROM conversations WHERE id=? AND tenant_id=? AND user_id=?")
      .bind(convId, tenant, user)
      .first<ConversationRow>();
    if (!conv) return reply({ reason_code: "NOT_FOUND" }, 404);
    const msgs = await db
      .prepare(
        "SELECT id,seq,prompt,attachment_name,run_id,response_json,created_at FROM conversation_messages WHERE conversation_id=? AND tenant_id=? ORDER BY seq ASC LIMIT 200",
      )
      .bind(convId, tenant)
      .all<MessageRow>();
    return reply({
      id: conv.id,
      title: conv.title,
      created_at: conv.created_at,
      updated_at: conv.updated_at,
      messages: msgs.results.map((m) => ({
        id: m.id,
        seq: m.seq,
        prompt: m.prompt,
        attachment_name: m.attachment_name,
        run_id: m.run_id,
        response: JSON.parse(m.response_json),
        created_at: m.created_at,
      })),
    });
  }

  if (request.method === "PATCH") {
    let body: Record<string, unknown>;
    try {
      const parsed = await readJsonBody(request, 2048);
      if (!parsed || typeof parsed !== "object" || Array.isArray(parsed)) {
        return reply({ reason_code: "INVALID_CONVERSATION_TITLE" }, 422);
      }
      body = parsed as Record<string, unknown>;
    } catch {
      return reply({ reason_code: "INVALID_OR_OVERSIZED_JSON" }, 400);
    }
    if (typeof body.title !== "string" || !body.title.trim() || body.title.trim().length > 120) {
      return reply({ reason_code: "INVALID_CONVERSATION_TITLE" }, 422);
    }
    const title = body.title.trim().replace(/\s+/g, " ");
    const now = new Date().toISOString();
    const updated = await db
      .prepare("UPDATE conversations SET title=?, updated_at=? WHERE id=? AND tenant_id=? AND user_id=? RETURNING id,title,created_at,updated_at")
      .bind(title, now, convId, tenant, user)
      .first<Pick<ConversationRow, "id" | "title" | "created_at" | "updated_at">>();
    if (!updated) return reply({ reason_code: "NOT_FOUND" }, 404);
    await db
      .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'conversation.renamed',?,?)")
      .bind(crypto.randomUUID(), tenant, user, convId, now)
      .run();
    return reply(updated);
  }

  if (request.method === "DELETE") {
    const existing = await db
      .prepare("SELECT id FROM conversations WHERE id=? AND tenant_id=? AND user_id=?")
      .bind(convId, tenant, user)
      .first<{ id: string }>();
    if (!existing) return reply({ reason_code: "NOT_FOUND" }, 404);
    const now = new Date().toISOString();
    await db.batch([
      db.prepare("DELETE FROM conversations WHERE id=? AND tenant_id=? AND user_id=?").bind(convId, tenant, user),
      db
        .prepare("INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id,created_at) VALUES (?,?,?,'conversation.deleted',?,?)")
        .bind(crypto.randomUUID(), tenant, user, convId, now),
    ]);
    return reply({ deleted: true, id: convId });
  }

  return null;
}
