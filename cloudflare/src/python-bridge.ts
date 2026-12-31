// Signed Worker -> FastAPI service assertions (exact wire parity with axiara/auth/service_assertion.py).
// Uses HKDF-SHA256 (salt="axiara-hkdf-v1", info="axiara-service-assertion-v1") + HMAC-SHA256.
// Binds assertions to HTTP method, path+query, workspace ID, and SHA-256 body digest.

export type AuthorityMode = "python" | "edge_legacy";

export interface BridgeEnv {
  AUTHORITY_MODE?: string;
  PYTHON_API_ORIGIN?: string;
  BRIDGE_ASSERTION_SECRET?: string;
  BRIDGE_ACTIVE_KID?: string;
  BRIDGE_ISSUER?: string;
  BRIDGE_AUDIENCE?: string;
  LEGACY_READONLY_ENABLED?: string;
}

const DEFAULT_ISSUER = "https://axiara-api.sathwikkumar271.workers.dev";
const DEFAULT_AUDIENCE = "axiara-python-api";
const HKDF_SALT = new TextEncoder().encode("axiara-hkdf-v1");
const HKDF_INFO = new TextEncoder().encode("axiara-service-assertion-v1");
const MAX_TTL_SECONDS = 120;
const MAX_CLOCK_SKEW_SECONDS = 5;
const MAX_BRIDGE_BODY_BYTES = 12 * 1024 * 1024;
const KID_RE = /^[A-Za-z0-9._-]{1,64}$/;

const FORWARDED_REQUEST_HEADERS = [
  "Content-Type",
  "Accept",
  "X-Workspace-Id",
  "X-Correlation-Id",
  "Idempotency-Key",
  "Last-Event-ID",
  "If-None-Match",
];

const LEGACY_PARTIAL_PREFIXES = [
  "/v1/contracts",
  "/v1/runs",
  "/v1/claims",
  "/v1/sources",
  "/v1/snapshots",
  "/v1/artifacts",
  "/v1/privacy/preview",
  "/v1/audit-events",
  "/v1/meta",
];

const MEMBERSHIP_PATH_RE = /^\/v1\/workspaces\/[^/]+\/(?:memberships(?:\/[^/]+)?|transfer-owner)$/;

function anyBridgeVarSet(env: BridgeEnv): boolean {
  return Boolean(
    env.PYTHON_API_ORIGIN?.trim()
    || env.BRIDGE_ASSERTION_SECRET?.trim()
    || env.BRIDGE_ACTIVE_KID?.trim()
    || env.BRIDGE_ISSUER?.trim()
    || env.BRIDGE_AUDIENCE?.trim(),
  );
}

export function resolveAuthorityMode(env: BridgeEnv): AuthorityMode {
  const raw = env.AUTHORITY_MODE?.trim();
  if (raw === "python" || raw === "edge_legacy") {
    return raw;
  }
  if (raw) {
    throw new Error("INVALID_AUTHORITY_MODE");
  }
  // If any bridge variable is present without AUTHORITY_MODE, assume python mode
  // so partial/incomplete bridge configuration fails closed instead of falling back to D1.
  return anyBridgeVarSet(env) ? "python" : "edge_legacy";
}

export function bridgeConfigured(
  env: BridgeEnv,
  options?: { allowInsecureOriginForTest?: boolean },
): boolean {
  if (!env.PYTHON_API_ORIGIN?.trim() || !env.BRIDGE_ASSERTION_SECRET || !env.BRIDGE_ACTIVE_KID?.trim()) return false;
  if (env.BRIDGE_ASSERTION_SECRET.length < 32) return false;
  if (!KID_RE.test(env.BRIDGE_ACTIVE_KID.trim())) return false;
  if (env.BRIDGE_ISSUER?.trim()) {
    try {
      const iss = new URL(env.BRIDGE_ISSUER.trim());
      if (iss.protocol !== "https:") return false;
    } catch {
      return false;
    }
  }
  try {
    const parsed = new URL(env.PYTHON_API_ORIGIN.trim());
    const allowedProto = parsed.protocol === "https:"
      || (Boolean(options?.allowInsecureOriginForTest)
        && parsed.protocol === "http:"
        && (parsed.hostname === "127.0.0.1" || parsed.hostname === "localhost"));
    return allowedProto && !parsed.username && !parsed.password && parsed.pathname === "/" && !parsed.search && !parsed.hash;
  } catch {
    return false;
  }
}

export function checkBridgeHealth(
  env: BridgeEnv,
  options?: { allowInsecureOriginForTest?: boolean },
): { ok: true; mode: AuthorityMode } | { ok: false; reason_code: "INVALID_AUTHORITY_MODE" | "BACKEND_BRIDGE_INCOMPLETE" } {
  let mode: AuthorityMode;
  try {
    mode = resolveAuthorityMode(env);
  } catch {
    return { ok: false, reason_code: "INVALID_AUTHORITY_MODE" };
  }
  if (mode === "python" && !bridgeConfigured(env, options)) {
    return { ok: false, reason_code: "BACKEND_BRIDGE_INCOMPLETE" };
  }
  if (mode === "edge_legacy" && anyBridgeVarSet(env) && !bridgeConfigured(env, options)) {
    return { ok: false, reason_code: "BACKEND_BRIDGE_INCOMPLETE" };
  }
  return { ok: true, mode };
}

export function shouldBridgePath(pathname: string, mode: AuthorityMode = "python"): boolean {
  if (mode === "python") {
    if (!pathname.startsWith("/v1/")) return false;
    if (pathname === "/v1/auth/me") return false;
    if (pathname === "/v1/legacy" || pathname.startsWith("/v1/legacy/")) return false;
    return true;
  }
  if (MEMBERSHIP_PATH_RE.test(pathname)) return true;
  return LEGACY_PARTIAL_PREFIXES.some((prefix) => pathname === prefix || pathname.startsWith(prefix + "/"));
}

function b64urlEncode(bytes: Uint8Array): string {
  let bin = "";
  for (let i = 0; i < bytes.length; i++) bin += String.fromCharCode(bytes[i]);
  return btoa(bin).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/g, "");
}

function b64urlDecode(str: string): Uint8Array<ArrayBuffer> {
  const padded = str.replace(/-/g, "+").replace(/_/g, "/") + "=".repeat((4 - (str.length % 4)) % 4);
  const bin = atob(padded);
  const buf = new ArrayBuffer(bin.length);
  const out = new Uint8Array(buf);
  for (let i = 0; i < bin.length; i++) out[i] = bin.charCodeAt(i);
  return out;
}

function sortKeysJson(obj: Record<string, unknown>): string {
  const sorted: Record<string, unknown> = {};
  for (const k of Object.keys(obj).sort()) sorted[k] = obj[k];
  return JSON.stringify(sorted);
}

async function sha256Hex(bytes: Uint8Array<ArrayBuffer>): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", bytes);
  return Array.from(new Uint8Array(digest), (b) => b.toString(16).padStart(2, "0")).join("");
}

function timingSafeEqualStr(a: string, b: string): boolean {
  if (a.length !== b.length) return false;
  let diff = 0;
  for (let i = 0; i < a.length; i++) diff |= a.charCodeAt(i) ^ b.charCodeAt(i);
  return diff === 0;
}

async function deriveHmacKey(secret: string): Promise<CryptoKey> {
  const baseKey = await crypto.subtle.importKey(
    "raw",
    new TextEncoder().encode(secret),
    "HKDF",
    false,
    ["deriveKey"],
  );
  return crypto.subtle.deriveKey(
    { name: "HKDF", hash: "SHA-256", salt: HKDF_SALT, info: HKDF_INFO },
    baseKey,
    { name: "HMAC", hash: "SHA-256", length: 256 },
    false,
    ["sign", "verify"],
  );
}

export async function mintBridgeAssertion(args: {
  secret: string;
  kid: string;
  issuer?: string;
  audience?: string;
  userId: string;
  email?: string;
  ttlSeconds?: number;
  jti?: string;
  nowSeconds?: number;
  method?: string;
  path?: string;
  workspaceId?: string | null;
  bodySha256?: string;
  authTimeSeconds?: number;
}): Promise<string> {
  const now = args.nowSeconds ?? Math.floor(Date.now() / 1000);
  const ttl = Math.min(Math.max(Math.floor(args.ttlSeconds ?? 60), 1), MAX_TTL_SECONDS);
  const header = { alg: "HS256", typ: "axiara+bridge", kid: args.kid };
  const payload: Record<string, unknown> = {
    iss: args.issuer ?? DEFAULT_ISSUER,
    aud: args.audience ?? DEFAULT_AUDIENCE,
    sub: args.userId,
    iat: now,
    exp: now + ttl,
    jti: args.jti ?? crypto.randomUUID(),
  };
  if (args.email) payload.email = args.email;
  // Genuine user password/OAuth authentication time — NEVER default to assertion `iat`!
  if (typeof args.authTimeSeconds === "number" && Number.isInteger(args.authTimeSeconds) && args.authTimeSeconds > 0) {
    payload.auth_time = args.authTimeSeconds;
  }
  if (args.method) payload.m = args.method.toUpperCase();
  if (args.path) payload.p = args.path;
  if (args.workspaceId !== undefined) payload.w = (args.workspaceId ?? "").trim().toLowerCase();
  if (args.bodySha256) payload.bh = args.bodySha256.toLowerCase();

  const hEnc = b64urlEncode(new TextEncoder().encode(sortKeysJson(header)));
  const pEnc = b64urlEncode(new TextEncoder().encode(sortKeysJson(payload)));
  const signingInput = `${hEnc}.${pEnc}`;
  const key = await deriveHmacKey(args.secret);
  const sig = new Uint8Array(
    await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(signingInput)),
  );
  return `${signingInput}.${b64urlEncode(sig)}`;
}

export async function verifyBridgeAssertion(args: {
  token: string;
  keyring: Record<string, string>;
  issuer?: string;
  audience?: string;
  nowSeconds?: number;
  expectedMethod?: string;
  expectedPath?: string;
  expectedWorkspaceId?: string | null;
  expectedBodySha256?: string;
}): Promise<{ ok: boolean; sub?: string; jti?: string; kid?: string; authTimeSeconds?: number }> {
  const parts = args.token.split(".");
  if (parts.length !== 3) return { ok: false };
  const [hEnc, pEnc, sEnc] = parts;
  let header: Record<string, unknown>;
  let payload: Record<string, unknown>;
  try {
    header = JSON.parse(new TextDecoder().decode(b64urlDecode(hEnc))) as Record<string, unknown>;
    payload = JSON.parse(new TextDecoder().decode(b64urlDecode(pEnc))) as Record<string, unknown>;
  } catch {
    return { ok: false };
  }
  const kid = typeof header.kid === "string" ? header.kid : "";
  if (header.alg !== "HS256" || header.typ !== "axiara+bridge" || !kid || !args.keyring[kid]) {
    return { ok: false };
  }
  const key = await deriveHmacKey(args.keyring[kid]);
  const valid = await crypto.subtle.verify(
    "HMAC",
    key,
    b64urlDecode(sEnc),
    new TextEncoder().encode(`${hEnc}.${pEnc}`),
  );
  if (!valid) return { ok: false };
  const now = args.nowSeconds ?? Math.floor(Date.now() / 1000);
  if (payload.iss !== (args.issuer ?? DEFAULT_ISSUER) || payload.aud !== (args.audience ?? DEFAULT_AUDIENCE)) {
    return { ok: false };
  }
  if (typeof payload.iat !== "number" || typeof payload.exp !== "number") return { ok: false };
  if (payload.exp < now - MAX_CLOCK_SKEW_SECONDS || payload.iat > now + MAX_CLOCK_SKEW_SECONDS || payload.exp - payload.iat > MAX_TTL_SECONDS) {
    return { ok: false };
  }
  if (typeof payload.sub !== "string" || !payload.sub.trim() || typeof payload.jti !== "string" || payload.jti.length < 16) {
    return { ok: false };
  }
  if (args.expectedMethod !== undefined && payload.m !== args.expectedMethod.toUpperCase()) return { ok: false };
  if (args.expectedPath !== undefined && payload.p !== args.expectedPath) return { ok: false };
  if (args.expectedWorkspaceId !== undefined) {
    const expWs = (args.expectedWorkspaceId ?? "").trim().toLowerCase();
    if (String(payload.w ?? "").trim().toLowerCase() !== expWs) return { ok: false };
  }
  if (args.expectedBodySha256 !== undefined) {
    const claimBh = typeof payload.bh === "string" ? payload.bh.toLowerCase() : "";
    if (!timingSafeEqualStr(claimBh, args.expectedBodySha256.toLowerCase())) return { ok: false };
  }
  let authTimeSeconds: number | undefined;
  if (payload.auth_time !== undefined && payload.auth_time !== null) {
    if (typeof payload.auth_time !== "number" || !Number.isInteger(payload.auth_time) || payload.auth_time <= 0 || payload.auth_time > now + MAX_CLOCK_SKEW_SECONDS) {
      return { ok: false };
    }
    authTimeSeconds = payload.auth_time;
  }
  return { ok: true, sub: payload.sub, jti: payload.jti, kid, authTimeSeconds };
}

async function readBoundedBody(request: Request, limit = MAX_BRIDGE_BODY_BYTES): Promise<Uint8Array<ArrayBuffer>> {
  if (!request.body) return new Uint8Array(new ArrayBuffer(0));
  const reader = request.body.getReader();
  const chunks: Uint8Array[] = [];
  let total = 0;
  for (;;) {
    const { done, value } = await reader.read();
    if (done) break;
    total += value.byteLength;
    if (total > limit) {
      await reader.cancel();
      throw new Error("BODY_TOO_LARGE");
    }
    chunks.push(value);
  }
  const buf = new ArrayBuffer(total);
  const out = new Uint8Array(buf);
  let offset = 0;
  for (const chunk of chunks) {
    out.set(chunk, offset);
    offset += chunk.byteLength;
  }
  return out;
}

export async function forwardToPythonApi(
  request: Request,
  env: BridgeEnv,
  user: { id: string; email?: string; authTimeSeconds?: number },
  fetcher: typeof fetch = fetch,
  options?: { allowInsecureOriginForTest?: boolean },
): Promise<Response> {
  const configuredOk = options?.allowInsecureOriginForTest
    ? Boolean(
      env.PYTHON_API_ORIGIN?.trim()
      && env.BRIDGE_ASSERTION_SECRET
      && env.BRIDGE_ASSERTION_SECRET.length >= 32
      && env.BRIDGE_ACTIVE_KID?.trim()
      && KID_RE.test(env.BRIDGE_ACTIVE_KID.trim()),
    )
    : bridgeConfigured(env);
  if (!configuredOk) {
    return Response.json({ reason_code: "BACKEND_BRIDGE_INCOMPLETE" }, { status: 503 });
  }
  const source = new URL(request.url);
  const targetPath = source.pathname + source.search;
  const target = new URL(targetPath, env.PYTHON_API_ORIGIN!.trim());
  const method = request.method.toUpperCase();
  const workspaceId = request.headers.get("X-Workspace-Id");

  let bodyBytes: Uint8Array<ArrayBuffer>;
  if (method === "GET" || method === "HEAD") {
    bodyBytes = new Uint8Array(new ArrayBuffer(0));
  } else {
    try {
      bodyBytes = await readBoundedBody(request);
    } catch {
      return Response.json({ reason_code: "BODY_TOO_LARGE" }, { status: 413 });
    }
  }
  const bodySha = await sha256Hex(bodyBytes);

  const assertion = await mintBridgeAssertion({
    secret: env.BRIDGE_ASSERTION_SECRET!,
    kid: env.BRIDGE_ACTIVE_KID!.trim(),
    issuer: env.BRIDGE_ISSUER?.trim() || undefined,
    audience: env.BRIDGE_AUDIENCE?.trim() || undefined,
    userId: user.id,
    email: user.email,
    method,
    path: targetPath,
    workspaceId: workspaceId ?? "",
    bodySha256: bodySha,
    authTimeSeconds: user.authTimeSeconds,
  });

  // Never forward cookies, browser Authorization headers, or unsigned identity headers.
  const outHeaders = new Headers();
  outHeaders.set("X-Axiara-Assertion", assertion);
  for (const name of FORWARDED_REQUEST_HEADERS) {
    const val = request.headers.get(name);
    if (val) outHeaders.set(name, val);
  }

  const isEventStream = source.pathname.endsWith("/events") || (request.headers.get("Accept") ?? "").includes("text/event-stream");
  const response = await fetcher(target.toString(), {
    method,
    headers: outHeaders,
    redirect: "error",
    signal: AbortSignal.timeout(isEventStream ? 300_000 : 60_000),
    body: method === "GET" || method === "HEAD" ? undefined : bodyBytes,
  });
  const respHeaders = new Headers(response.headers);
  respHeaders.set("Cache-Control", "no-store");
  respHeaders.set("X-Content-Type-Options", "nosniff");
  respHeaders.set("X-Frame-Options", "DENY");
  respHeaders.set("Referrer-Policy", "no-referrer");
  respHeaders.set("X-Axiara-Authority", "python-api");
  return new Response(response.body, { status: response.status, headers: respHeaders });
}
