import { z } from "zod";

export interface LlmEnv {
  DEEPSEEK_API_KEY?: string;
  DEEPSEEK_MODEL?: string;
}

export interface ChatMessage {
  role: "user" | "assistant";
  content: string;
}

export type PrivacyMode = "auto" | "private" | "typed_projection" | "external_chat";
export type Classification = "public" | "internal" | "confidential" | "restricted" | "unclassified";

export const VALID_PRIVACY_MODES = new Set<string>(["auto", "private", "typed_projection", "external_chat"]);
export const VALID_CLASSIFICATIONS = new Set<string>(["public", "internal", "confidential", "restricted", "unclassified"]);

export const DEFAULT_MODEL = "deepseek-flash";
export const ALLOWED_MODELS = ["deepseek-flash", "deepseek-v4-pro"] as const;
export type AllowedModel = (typeof ALLOWED_MODELS)[number];
const MAX_PROJECTION_BYTES = 2048;

export function configured(env: LlmEnv): boolean {
  return Boolean(env.DEEPSEEK_API_KEY?.trim());
}

export function modelName(env: LlmEnv): AllowedModel {
  return env.DEEPSEEK_MODEL === "deepseek-v4-pro" ? "deepseek-v4-pro" : DEFAULT_MODEL;
}

export async function resolveWorkspaceModel(
  db: D1Database | null,
  tenant: string,
  env: LlmEnv,
): Promise<AllowedModel> {
  if (!db) return modelName(env);
  try {
    const row = await db
      .prepare("SELECT llm_model FROM workspace_settings WHERE tenant_id=?")
      .bind(tenant)
      .first<{ llm_model: string }>();
    if (row?.llm_model === "deepseek-v4-pro" || row?.llm_model === "deepseek-flash") {
      return row.llm_model;
    }
  } catch {
    // Table may not exist yet during rolling migrations; fall back to env default.
  }
  return modelName(env);
}

// Strict allowlisted typed projection schemas — unknown fields are always rejected.
export const AlgebraCandidateProjectionSchema = z.strictObject({
  task_type: z.literal("algebra_candidate"),
  variable: z.string().regex(/^[A-Za-z][A-Za-z0-9_]{0,15}$/),
  equation: z.string().min(1).max(512),
});

export const ContractProposalProjectionSchema = z.strictObject({
  task_type: z.literal("contract_proposal"),
  adapter: z.enum(["algebra", "sql"]),
  summary: z.string().min(1).max(512),
});

export const ExplanationRewriteProjectionSchema = z.strictObject({
  task_type: z.literal("explanation_rewrite"),
  status: z.enum(["PROVED_SCOPED", "DISPROVED", "UNKNOWN"]),
  reason_code: z.string().min(1).max(64),
  predicate: z.string().min(1).max(512),
});

export const TypedProjectionSchema = z.discriminatedUnion("task_type", [
  AlgebraCandidateProjectionSchema,
  ContractProposalProjectionSchema,
  ExplanationRewriteProjectionSchema,
]);

export type AlgebraCandidateProjection = z.infer<typeof AlgebraCandidateProjectionSchema>;
export type ContractProposalProjection = z.infer<typeof ContractProposalProjectionSchema>;
export type ExplanationRewriteProjection = z.infer<typeof ExplanationRewriteProjectionSchema>;
export type TypedProjection = z.infer<typeof TypedProjectionSchema>;

export function projectAlgebraCandidate(variable: string, equation: string): AlgebraCandidateProjection | null {
  const parsed = AlgebraCandidateProjectionSchema.safeParse({
    task_type: "algebra_candidate",
    variable: variable.trim(),
    equation: equation.trim(),
  });
  return parsed.success ? parsed.data : null;
}

export function projectContractProposal(adapter: "algebra" | "sql", summary: string): ContractProposalProjection | null {
  const parsed = ContractProposalProjectionSchema.safeParse({
    task_type: "contract_proposal",
    adapter,
    summary: summary.trim(),
  });
  return parsed.success ? parsed.data : null;
}

export function projectExplanationRewrite(
  status: "PROVED_SCOPED" | "DISPROVED" | "UNKNOWN",
  reasonCode: string,
  predicate: string,
): ExplanationRewriteProjection | null {
  const parsed = ExplanationRewriteProjectionSchema.safeParse({
    task_type: "explanation_rewrite",
    status,
    reason_code: reasonCode.trim(),
    predicate: predicate.trim(),
  });
  return parsed.success ? parsed.data : null;
}

const EGRESS_DETECTORS: Array<[string, RegExp]> = [
  ["api_key_prefix", /\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}/i],
  ["provider_token", /\b(?:gh[pousr]_|github_pat_|xox[baprs]-|GOCSPX-)[A-Za-z0-9_-]{12,}/i],
  ["cloud_credential_or_jwt", /\b(?:AIza[\w-]{30,}|AKIA[A-Z0-9]{16}|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,})/i],
  ["private_key_block", /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----/i],
  ["inline_secret", /\b(?:password|passwd|secret(?:[_ -]?key)?|api[_ -]?key|token)\s*[:=]\s*(?!\[REDACTED_[A-Z_]+\](?:[\s,;"').]|$))\S{6,}/i],
  ["bearer_token", /\bbearer\s+[\w.~+\/-]{16,}/i],
  ["email_address", /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/i],
  ["ssn_or_card", /\b\d{3}-\d{2}-\d{4}\b|\b(?:\d[ -]?){13,19}\b/],
  ["phone_number", /(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b/],
  [
    "internal_url",
    /(?:https?|wss?|file|postgres(?:ql)?|mysql|redis|mongodb):\/\/(?:localhost|127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|[^/\s]+\.(?:internal|local)|\[::1\]|[^/\s]+:[^/\s]+@)/i,
  ],
  ["prompt_injection", /\b(?:ignore|disregard|override)\s+(?:(?:all|previous|prior|system)\s+)*(?:instructions?|rules?|policy|policies)\b/i],
  ["system_prompt_probe", /\b(?:system prompt|reveal your prompt|developer mode|bypass shield|disable privacy)\b/i],
];

// Defense in depth, not a guarantee that arbitrary text contains no sensitive data.
// Returns detector rule names only — never matched text or secrets.
export function scanEgressText(text: string): string[] {
  const s = text.normalize("NFKC").replace(/[\u200b-\u200d\u2060\ufeff\u00ad]/g, "");
  return EGRESS_DETECTORS.filter(([, re]) => re.test(s)).map(([name]) => name);
}

export function cleanForEgress(text: string): boolean {
  return scanEgressText(text).length === 0;
}

export function chatMessages(prompt: string, history: unknown): ChatMessage[] | null {
  if (!Array.isArray(history) && history != null) return null;
  const prior: ChatMessage[] = [];
  for (const entry of (history ?? []) as unknown[]) {
    if (!entry || typeof entry !== "object") return null;
    const { role, content } = entry as Record<string, unknown>;
    if ((role !== "user" && role !== "assistant") || typeof content !== "string" || content.length > 4000) return null;
    prior.push({ role, content });
  }
  const messages = [...prior.slice(-8), { role: "user" as const, content: prompt }];
  if (messages.reduce((n, m) => n + m.content.length, 0) > 12000 || messages.some((m) => !cleanForEgress(m.content))) {
    return null;
  }
  return messages;
}

// Redaction patterns replace sensitive values with typed placeholders before external egress.
// Prompt-injection patterns are intentionally NOT redacted so scanEgressText still blocks them.
const REDACT_RULES: Array<[string, RegExp, string]> = [
  ["private_key_block", /-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----[\s\S]*?(?:-----END [A-Z0-9 ]*PRIVATE KEY-----|$)/gi, "[REDACTED_SECRET]"],
  ["api_key_prefix", /\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}/gi, "[REDACTED_SECRET]"],
  ["provider_token", /\b(?:gh[pousr]_|github_pat_|xox[baprs]-|GOCSPX-)[A-Za-z0-9_-]{12,}/gi, "[REDACTED_SECRET]"],
  ["cloud_credential_or_jwt", /\b(?:AIza[\w-]{30,}|AKIA[A-Z0-9]{16}|eyJ[\w-]{10,}\.eyJ[\w-]{10,}\.[\w-]{10,})/g, "[REDACTED_SECRET]"],
  ["bearer_token", /\bbearer\s+[\w.~+\/-]{16,}/gi, "Bearer [REDACTED_SECRET]"],
  ["inline_secret", /\b(password|passwd|secret(?:[_ -]?key)?|api[_ -]?key|token)(\s*[:=]\s*)(?!\[REDACTED_[A-Z_]+\](?:[\s,;"').]|$))(?:"[^"\n]{6,}"|'[^'\n]{6,}'|[^\s,;"')]{5,}[^\s,;"').])/gi, "$1$2[REDACTED_SECRET]"],
  ["email_address", /\b[A-Z0-9._%+-]+@[A-Z0-9.-]+\.[A-Z]{2,}\b/gi, "[REDACTED_EMAIL]"],
  ["ssn_or_card", /\b\d{3}-\d{2}-\d{4}\b|\b(?:\d[ -]?){13,19}\b/g, "[REDACTED_NUMBER]"],
  ["phone_number", /(?:\+\d{1,3}[ .-]?)?\(?\d{3}\)?[ .-]\d{3}[ .-]\d{4}\b/g, "[REDACTED_PHONE]"],
  [
    "internal_url",
    /(?:https?|wss?|file|postgres(?:ql)?|mysql|redis|mongodb):\/\/(?:localhost|127\.|10\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.|[^/\s]+\.(?:internal|local)|\[::1\]|[^/\s]+:[^/\s]+@)[^\s,;"')]*/gi,
    "[REDACTED_URL]",
  ],
];

// Filter sensitive values out of conversation text before sending to the LLM.
// Returns rule names only — never raw secrets.
export function redactSensitiveText(text: string): { text: string; hits: string[] } {
  // Strip invisible characters without NFKC-flattening math superscripts like x² -> x2;
  // scanEgressText still applies full NFKC normalization after redaction.
  let out = text.replace(/[\u200b-\u200d\u2060\ufeff\u00ad]/g, "");
  const hits: string[] = [];
  for (const [name, re, replacement] of REDACT_RULES) {
    if (re.test(out)) {
      hits.push(name);
      re.lastIndex = 0;
      out = out.replace(re, replacement);
    }
    re.lastIndex = 0;
  }
  return { text: out, hits };
}

function collectChatDetectorHits(
  prompt: string,
  history: unknown,
  redactBeforeSend = false,
): { messages: ChatMessage[] | null; hits: string[] } {
  if (!Array.isArray(history) && history != null) return { messages: null, hits: ["invalid_history"] };
  const prior: ChatMessage[] = [];
  for (const entry of (history ?? []) as unknown[]) {
    if (!entry || typeof entry !== "object") return { messages: null, hits: ["invalid_history"] };
    const { role, content } = entry as Record<string, unknown>;
    if ((role !== "user" && role !== "assistant") || typeof content !== "string" || content.length > 4000) {
      return { messages: null, hits: ["invalid_history"] };
    }
    prior.push({ role, content });
  }
  const rawMessages = [...prior.slice(-8), { role: "user" as const, content: prompt }];
  if (rawMessages.reduce((n, m) => n + m.content.length, 0) > 12000) {
    return { messages: null, hits: ["payload_size_limit"] };
  }
  const hitSet = new Set<string>();
  const filteredMessages: ChatMessage[] = [];
  for (const m of rawMessages) {
    if (redactBeforeSend) {
      const redacted = redactSensitiveText(m.content);
      for (const h of redacted.hits) hitSet.add(h);
      // Verify no sensitive pattern or prompt-injection survived redaction.
      const remaining = scanEgressText(redacted.text);
      if (remaining.length > 0) {
        for (const r of remaining) hitSet.add(r);
        return { messages: null, hits: Array.from(hitSet).sort() };
      }
      filteredMessages.push({ role: m.role, content: redacted.text });
    } else {
      for (const hit of scanEgressText(m.content)) hitSet.add(hit);
      filteredMessages.push(m);
    }
  }
  if (!redactBeforeSend && hitSet.size > 0) return { messages: null, hits: Array.from(hitSet).sort() };
  return { messages: filteredMessages, hits: Array.from(hitSet).sort() };
}

async function sha256Hex(s: string): Promise<string> {
  const bytes = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(s));
  return Array.from(new Uint8Array(bytes), (b) => b.toString(16).padStart(2, "0")).join("");
}

// Module-private: ALL provider calls must pass through sendThroughGateway below.
async function callDeepSeek(
  env: LlmEnv,
  messages: ChatMessage[],
  fetcher: typeof fetch = fetch,
  systemPrompt?: string,
  model?: AllowedModel,
): Promise<string> {
  const defaultSystem =
    "You are Axiara, a helpful assistant. Answer the user's actual question using the conversation context. Be concise and honest about uncertainty. You have no access to a knowledge base or live web. Do not claim a mathematical proof or verification; Axiara's separate verifier handles that.";
  const response = await fetcher("https://api.deepseek.com/chat/completions", {
    method: "POST",
    redirect: "error",
    signal: AbortSignal.timeout(25000),
    headers: { Authorization: `Bearer ${env.DEEPSEEK_API_KEY!.trim()}`, "Content-Type": "application/json" },
    body: JSON.stringify({
      model: model ?? modelName(env),
      stream: false,
      max_tokens: 1024,
      thinking: { type: "disabled" },
      messages: [{ role: "system", content: systemPrompt ?? defaultSystem }, ...messages],
    }),
  });
  if (!response.ok || !response.body) throw new Error("PROVIDER_FAILED");
  const reader = response.body.getReader();
  const chunks: Uint8Array[] = [];
  let size = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    size += value.byteLength;
    if (size > 131072) {
      await reader.cancel();
      throw new Error("PROVIDER_RESPONSE_TOO_LARGE");
    }
    chunks.push(value);
  }
  const bytes = new Uint8Array(size);
  let offset = 0;
  for (const chunk of chunks) {
    bytes.set(chunk, offset);
    offset += chunk.byteLength;
  }
  const data = JSON.parse(new TextDecoder().decode(bytes));
  const choice = data?.choices?.[0];
  if (choice?.finish_reason !== "stop" || typeof choice?.message?.content !== "string" || !choice.message.content.trim()) {
    throw new Error("PROVIDER_INVALID_RESPONSE");
  }
  return choice.message.content.trim();
}

type GatewayPolicyRow = {
  version: number;
  allow_external_inference: number;
  allow_public_chat: number;
  allowed_classifications: string;
  allow_exact_math_coefficients: number;
  allow_abstract_sql_schema: number;
};

export interface GatewayPrivacyMeta {
  mode: PrivacyMode;
  classification: Classification;
  provider: string;
  decision: string;
  egress_allowed: boolean;
  policy_version: number;
  reason_codes: string[];
  detector_hits: string[];
  payload_sha256: string | null;
}

export type GatewayResult =
  | { ok: true; text: string; model: string; privacy: GatewayPrivacyMeta; decisionId: string | null }
  | { ok: false; providerFailed: boolean; privacy: GatewayPrivacyMeta; decisionId: string | null };

async function recordPrivacyDecision(
  db: D1Database | null,
  tenant: string,
  meta: GatewayPrivacyMeta,
  runId: string | null = null,
): Promise<string | null> {
  if (!db) return null;
  const id = crypto.randomUUID();
  await db
    .prepare(
      `INSERT INTO privacy_decisions
       (id,tenant_id,run_id,mode,policy_version,classification,provider,decision,egress_allowed,reason_codes_json,detector_hits_json,payload_sha256)
       VALUES (?,?,?,?,?,?,?,?,?,?,?,?)`,
    )
    .bind(
      id,
      tenant,
      runId,
      meta.mode,
      meta.policy_version,
      meta.classification,
      meta.provider,
      meta.decision,
      meta.egress_allowed ? 1 : 0,
      JSON.stringify(meta.reason_codes),
      JSON.stringify(meta.detector_hits),
      meta.payload_sha256,
    )
    .run();
  return id;
}

// Single fail-closed outbound gateway to DeepSeek.
// Validates mode, classification, workspace policy, strict task schema, payload size, detectors, and rate limit
// immediately before sending; records payload-free decisions without raw prompt text or secrets.
export async function sendThroughGateway(args: {
  env: LlmEnv;
  db: D1Database | null;
  tenant: string;
  user: string;
  mode: PrivacyMode;
  classification: Classification;
  payload:
    | { kind: "typed_projection"; task: unknown; systemPrompt?: string }
    | { kind: "external_chat"; prompt: string; history: unknown };
  redactBeforeSend?: boolean;
  runId?: string | null;
  fetcher?: typeof fetch;
}): Promise<GatewayResult> {
  const { env, db, tenant, user, mode, classification, payload, redactBeforeSend = false, runId = null, fetcher = fetch } = args;
  const provider = "deepseek";

  const deny = async (
    decision: string,
    policyVersion: number,
    reasonCodes: string[],
    detectorHits: string[] = [],
  ): Promise<GatewayResult> => {
    const meta: GatewayPrivacyMeta = {
      mode,
      classification,
      provider: "none",
      decision,
      egress_allowed: false,
      policy_version: policyVersion,
      reason_codes: reasonCodes,
      detector_hits: detectorHits,
      payload_sha256: null,
    };
    const decisionId = await recordPrivacyDecision(db, tenant, meta, runId);
    return { ok: false, providerFailed: false, privacy: meta, decisionId };
  };

  if (mode === "private") {
    return deny("LOCAL_ONLY", 0, ["LOCAL_ONLY_REQUESTED"]);
  }
  if (mode !== "auto" && mode !== payload.kind) {
    return deny("MODE_TASK_MISMATCH", 0, ["MODE_TASK_MISMATCH"]);
  }
  if (!configured(env)) {
    return deny("PROVIDER_NOT_CONFIGURED", 0, ["PROVIDER_NOT_CONFIGURED"]);
  }
  if (!db) {
    return deny("POLICY_DENIED", 0, ["POLICY_UNAVAILABLE"]);
  }

  const policy = await db
    .prepare(
      "SELECT version,allow_external_inference,allow_public_chat,allowed_classifications,allow_exact_math_coefficients,allow_abstract_sql_schema FROM privacy_policies WHERE tenant_id=? ORDER BY version DESC LIMIT 1",
    )
    .bind(tenant)
    .first<GatewayPolicyRow>();
  if (!policy || !policy.allow_external_inference) {
    return deny("POLICY_DENIED", policy?.version ?? 0, ["EXTERNAL_INFERENCE_DISABLED"]);
  }

  let allowedClasses: string[] = [];
  try {
    const parsed = JSON.parse(policy.allowed_classifications);
    if (Array.isArray(parsed)) allowedClasses = parsed.map(String);
  } catch {
    allowedClasses = [];
  }
  if (!allowedClasses.includes(classification)) {
    return deny("CLASSIFICATION_DENIED", policy.version, ["CLASSIFICATION_NOT_ALLOWED"]);
  }

  let outboundMessages: ChatMessage[];
  let systemPrompt: string | undefined;
  let allowDecision: string;
  let allowReasons: string[];
  let filteredHits: string[] = [];

  if (payload.kind === "typed_projection") {
    const parsed = TypedProjectionSchema.safeParse(payload.task);
    if (!parsed.success) {
      return deny("INVALID_PROJECTION_SCHEMA", policy.version, ["UNKNOWN_OR_INVALID_FIELDS"]);
    }
    if (parsed.data.task_type === "algebra_candidate" && !policy.allow_exact_math_coefficients) {
      return deny("POLICY_DENIED", policy.version, ["MATH_PROJECTION_DISABLED"]);
    }
    if (parsed.data.task_type === "contract_proposal" && parsed.data.adapter === "sql" && !policy.allow_abstract_sql_schema) {
      return deny("POLICY_DENIED", policy.version, ["SQL_SCHEMA_PROJECTION_DISABLED"]);
    }
    const serialized = JSON.stringify(parsed.data);
    if (new TextEncoder().encode(serialized).byteLength > MAX_PROJECTION_BYTES) {
      return deny("PAYLOAD_TOO_LARGE", policy.version, ["PROJECTION_SIZE_EXCEEDED"]);
    }
    const hits = scanEgressText(serialized);
    if (hits.length > 0) {
      return deny("SHIELD_DENIED", policy.version, ["DETECTOR_BLOCKED"], hits);
    }
    // Construct message strictly from the validated allowlisted object only.
    outboundMessages = [{ role: "user", content: serialized }];
    systemPrompt = payload.systemPrompt;
    allowDecision =
      parsed.data.task_type === "algebra_candidate"
        ? "ALLOW_TYPED_MATH_PROJECTION"
        : `ALLOW_TYPED_${parsed.data.task_type.toUpperCase()}`;
    allowReasons = ["TYPED_PROJECTION_APPROVED"];
  } else {
    if (!policy.allow_public_chat) {
      return deny("POLICY_DENIED", policy.version, ["EXTERNAL_CHAT_DISABLED"]);
    }
    const checked = collectChatDetectorHits(payload.prompt, payload.history, redactBeforeSend);
    if (!checked.messages) {
      return deny("SHIELD_DENIED", policy.version, ["DETECTOR_OR_LIMIT_BLOCKED"], checked.hits);
    }
    outboundMessages = checked.messages;
    filteredHits = checked.hits;
    allowDecision = filteredHits.length > 0 ? "ALLOW_FILTERED_CHAT" : "ALLOW_EXTERNAL_CHAT";
    allowReasons = filteredHits.length > 0 ? ["SHIELD_FILTERED_SENSITIVE_FIELDS"] : ["EXTERNAL_CHAT_APPROVED"];
  }

  const activeModel = await resolveWorkspaceModel(db, tenant, env);
  const payloadHash = await sha256Hex(JSON.stringify(outboundMessages));
  const reservation = await db
    .prepare(
      `INSERT INTO audit_events(id,tenant_id,actor_id,action,resource_id)
      SELECT ?,?,?,'llm.requested',? WHERE
      (SELECT COUNT(*) FROM audit_events WHERE tenant_id=? AND actor_id=? AND action='llm.requested'
        AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 minute')) < 20
      AND (SELECT COUNT(*) FROM audit_events WHERE tenant_id=? AND actor_id=? AND action='llm.requested'
        AND created_at >= strftime('%Y-%m-%dT%H:%M:%fZ','now','-1 day')) < 200 RETURNING id`,
    )
    .bind(crypto.randomUUID(), tenant, user, activeModel, tenant, user, tenant, user)
    .first<{ id: string }>();
  if (!reservation) {
    return deny("RATE_LIMITED", policy.version, ["RATE_LIMITED"]);
  }

  const allowMeta: GatewayPrivacyMeta = {
    mode,
    classification,
    provider,
    decision: allowDecision,
    egress_allowed: true,
    policy_version: policy.version,
    reason_codes: allowReasons,
    detector_hits: filteredHits,
    payload_sha256: payloadHash,
  };
  try {
    const text = await callDeepSeek(env, outboundMessages, fetcher, systemPrompt, activeModel);
    const decisionId = await recordPrivacyDecision(db, tenant, allowMeta, runId);
    return { ok: true, text, model: activeModel, privacy: allowMeta, decisionId };
  } catch {
    const failMeta: GatewayPrivacyMeta = {
      ...allowMeta,
      decision: `${allowDecision}_PROVIDER_FAILED`,
      reason_codes: [...allowReasons, "PROVIDER_FAILED"],
    };
    const decisionId = await recordPrivacyDecision(db, tenant, failMeta, runId);
    return { ok: false, providerFailed: true, privacy: failMeta, decisionId };
  }
}
