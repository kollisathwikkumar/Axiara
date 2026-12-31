import { betterAuth } from "better-auth";
import { dash, sendEmail } from "@better-auth/infra";

export interface AuthEnv {
  DB: D1Database;
  BETTER_AUTH_SECRET?: string;
  BETTER_AUTH_API_KEY?: string;
  GOOGLE_CLIENT_ID?: string;
  GOOGLE_CLIENT_SECRET?: string;
}

export const PUBLIC_ORIGIN = "https://axiara-workspace.pages.dev";
export function allowedOrigin(origin: string | null): boolean {
  return origin === PUBLIC_ORIGIN || Boolean(origin && /^https:\/\/[a-z0-9-]+\.axiara-workspace\.pages\.dev$/.test(origin));
}
export function googleEnabled(env: AuthEnv): boolean {
  return Boolean(env.GOOGLE_CLIENT_ID && env.GOOGLE_CLIENT_SECRET);
}
export function createAuth(env: AuthEnv, ctx?: ExecutionContext) {
  if (!env.BETTER_AUTH_SECRET || env.BETTER_AUTH_SECRET.length < 32) return null;
  return betterAuth({
    database: env.DB,
    secret: env.BETTER_AUTH_SECRET,
    baseURL: PUBLIC_ORIGIN,
    basePath: "/api/auth",
    trustedOrigins: [PUBLIC_ORIGIN, "https://*.axiara-workspace.pages.dev"],
    emailAndPassword: {
      enabled: true, autoSignIn: false, requireEmailVerification: true, minPasswordLength: 12, maxPasswordLength: 128,
      revokeSessionsOnPasswordReset: true, resetPasswordTokenExpiresIn: 3600,
      ...(env.BETTER_AUTH_API_KEY ? { sendResetPassword: async ({ user, url }) => {
        try {
          const result = await sendEmail({
            template: "reset-password", to: user.email,
            variables: { resetLink: url, userEmail: user.email, userName: user.name, appName: "Axiara", expirationMinutes: "60" },
          }, { apiKey: env.BETTER_AUTH_API_KEY });
          if (!result.success) console.error("PASSWORD_RESET_DELIVERY_FAILED");
        } catch { console.error("PASSWORD_RESET_DELIVERY_FAILED"); }
      } } : {}),
    },
    emailVerification: {
      sendOnSignUp: true, autoSignInAfterVerification: true, expiresIn: 3600,
      ...(env.BETTER_AUTH_API_KEY ? { sendVerificationEmail: async ({ user, url }) => {
        try {
          const result = await sendEmail({
            template: "verify-email", to: user.email,
            variables: { verificationUrl: url, userEmail: user.email, userName: user.name, appName: "Axiara", expirationMinutes: "60" },
          }, { apiKey: env.BETTER_AUTH_API_KEY });
          if (!result.success) console.error("VERIFICATION_EMAIL_DELIVERY_FAILED");
        } catch { console.error("VERIFICATION_EMAIL_DELIVERY_FAILED"); }
      } } : {}),
    },
    socialProviders: googleEnabled(env) ? {
      google: { clientId: env.GOOGLE_CLIENT_ID!, clientSecret: env.GOOGLE_CLIENT_SECRET!, disableSignUp: false },
    } : {},
    advanced: { useSecureCookies: true, ipAddress: { ipAddressHeaders: ["cf-connecting-ip"] },
      ...(ctx ? { backgroundTasks: { handler: (promise: Promise<unknown>) => ctx.waitUntil(promise) } } : {}),
    },
    rateLimit: { enabled: true, storage: "database", window: 60, max: 30,
      customRules: {
        "/sign-in/email": { window: 60, max: 5 },
        "/sign-up/email": { window: 300, max: 5 },
        "/send-verification-email": { window: 300, max: 5 },
        "/sign-in/social": { window: 60, max: 10 },
        "/request-password-reset": { window: 300, max: 5 },
        "/reset-password": { window: 300, max: 10 },
      } },
    // Infrastructure is opt-in: its dashboard sends data to a separate service.
    plugins: env.BETTER_AUTH_API_KEY ? [dash({ apiKey: env.BETTER_AUTH_API_KEY })] : [],
  });
}
async function sha256(value: string): Promise<string> {
  const digest = await crypto.subtle.digest("SHA-256", new TextEncoder().encode(value));
  return Array.from(new Uint8Array(digest), b => b.toString(16).padStart(2, "0")).join("");
}
const AUTH_SECURITY_HEADERS = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
  "X-Frame-Options": "DENY",
  "Referrer-Policy": "no-referrer",
};
const error = (code: string, status: number) => Response.json({ reason_code: code }, {
  status, headers: AUTH_SECURITY_HEADERS,
});
async function cookieOnly(response: Response): Promise<Response> {
  if (!response.ok) return response;
  const headers = new Headers(response.headers);
  headers.set("Cache-Control", "no-store");
  headers.set("X-Content-Type-Options", "nosniff");
  headers.set("X-Frame-Options", "DENY");
  headers.set("Referrer-Policy", "no-referrer");
  headers.delete("Content-Length");
  return Response.json({ ok: true }, { status: response.status, headers });
}

export async function handleAuth(request: Request, env: AuthEnv, ctx?: ExecutionContext): Promise<Response> {
  const auth = createAuth(env, ctx);
  if (!auth) return error("AUTH_NOT_CONFIGURED", 503);
  const path = new URL(request.url).pathname;
  if (path === "/api/auth/config" && request.method === "GET")
    return Response.json({ google: googleEnabled(env), passwordReset: Boolean(env.BETTER_AUTH_API_KEY) },
      { headers: { "Cache-Control": "no-store" } });
  // Infra authenticates dashboard requests with its signed JWT middleware.
  // Do not treat a normal application session as a dashboard admin credential.
  if (path.startsWith("/api/auth/dash/")) {
    if (!env.BETTER_AUTH_API_KEY || !["GET", "POST"].includes(request.method))
      return error("NOT_FOUND", 404);
    return auth.handler(request);
  }
  if (request.method !== "GET" && (request.method !== "POST" || !allowedOrigin(request.headers.get("Origin"))))
    return error("ORIGIN_DENIED", 403);
  if ((path === "/api/auth/sign-up/email" || path === "/api/auth/send-verification-email") && request.method === "POST") {
    if (!env.BETTER_AUTH_API_KEY) return error("EMAIL_NOT_CONFIGURED", 503);
    const reader = request.body?.getReader();
    if (!reader) return error("INVALID_REQUEST", 400);
    let size = 0, text = "";
    const decoder = new TextDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > 4096) { await reader.cancel(); return error("INVALID_REQUEST", 400); }
      text += decoder.decode(value, { stream: true });
    }
    text += decoder.decode();
    let body: { email?: unknown; name?: unknown; password?: unknown };
    try { body = JSON.parse(text) as typeof body; } catch { return error("INVALID_REQUEST", 400); }
    if (!body || typeof body.email !== "string" || body.email.length > 254 ||
      !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(body.email.trim())) return error("INVALID_REQUEST", 422);
    const data: Record<string, string> = { email: body.email.trim().toLowerCase(), callbackURL: PUBLIC_ORIGIN + "/ask" };
    if (path === "/api/auth/sign-up/email") {
      if (typeof body.name !== "string" || !body.name.trim() || body.name.length > 100 ||
          typeof body.password !== "string" || body.password.length < 12 || body.password.length > 128)
        return error("INVALID_REQUEST", 422);
      data.name = body.name.trim(); data.password = body.password;
    }
    const headers = new Headers(request.headers);
    headers.set("Content-Type", "application/json");
    const result = await auth.handler(new Request(request.url, { method: "POST", headers, body: JSON.stringify(data) }));
    if (!result.ok) return result;
    return Response.json({ ok: true }, { headers: { "Cache-Control": "no-store" } });
  }
  if (path === "/api/auth/verify-email" && request.method === "GET") {
    const url = new URL(request.url);
    const token = url.searchParams.get("token");
    if (!token || !/^[A-Za-z0-9_.-]{20,2048}$/.test(token)) return error("INVALID_TOKEN", 400);
    url.search = "";
    url.searchParams.set("token", token);
    url.searchParams.set("callbackURL", PUBLIC_ORIGIN + "/ask");
    return auth.handler(new Request(url, request));
  }
  if (path === "/api/auth/register-invite" && request.method === "POST") {
    const reader = request.body?.getReader();
    if (!reader) return error("INVALID_REQUEST", 400);
    let size = 0, text = "";
    const decoder = new TextDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > 2048) { await reader.cancel(); return error("INVALID_REQUEST", 400); }
      text += decoder.decode(value, { stream: true });
    }
    text += decoder.decode();
    let body: { code?: unknown; password?: unknown; name?: unknown };
    try { body = JSON.parse(text) as typeof body; } catch { return error("INVALID_REQUEST", 400); }
    if (!body || typeof body.code !== "string" || !/^[A-Za-z0-9_-]{40,128}$/.test(body.code)
      || typeof body.password !== "string" || body.password.length < 12 || body.password.length > 128
      || typeof body.name !== "string" || !body.name.trim() || body.name.length > 100)
      return error("INVALID_REQUEST", 422);
    const hash = await sha256(body.code);
    const invite = await env.DB.prepare(
      "UPDATE auth_invites SET consumed_at=? WHERE token_hash=? AND consumed_at IS NULL AND expires_at>? RETURNING email,legacy_user_id",
    ).bind(Date.now(), hash, Date.now()).first<{ email: string; legacy_user_id: string | null }>();
    if (!invite) return error("INVALID_OR_EXPIRED_INVITE", 400);
    let newUserId: string | undefined;
    try {
      const signup = await auth.api.signUpEmail({
        body: { email: invite.email, password: body.password, name: body.name.trim() },
        headers: request.headers, asResponse: true,
      });
      if (!signup.ok) throw new Error("SIGNUP_FAILED");
      const data = await signup.json() as { user?: { id?: string } };
      newUserId = data.user?.id;
      if (!newUserId) throw new Error("SIGNUP_FAILED");
      // The admin-issued, email-bound invitation authorizes the identity transfer.
      const statements = [
        env.DB.prepare('UPDATE "user" SET emailVerified=1 WHERE id=?').bind(newUserId),
      ];
      if (invite.legacy_user_id) statements.push(env.DB.prepare(
        "UPDATE memberships SET user_id=? WHERE user_id=? AND lower(email)=lower(?)",
      ).bind(newUserId, invite.legacy_user_id, invite.email));
      await env.DB.batch(statements);
    } catch {
      if (newUserId) await env.DB.prepare('DELETE FROM "user" WHERE id=?').bind(newUserId).run();
      await env.DB.prepare("UPDATE auth_invites SET consumed_at=NULL WHERE token_hash=?").bind(hash).run();
      return error("REGISTRATION_FAILED", 400);
    }
    return cookieOnly(await auth.api.signInEmail({ body: { email: invite.email, password: body.password },
      headers: request.headers, asResponse: true }));
  }
  // OAuth state cookies belong to the canonical Pages origin only.
  if (path === "/api/auth/sign-in/social" && request.method === "POST") {
    if (!googleEnabled(env)) return error("GOOGLE_NOT_CONFIGURED", 503);
    if (request.headers.get("Origin") !== PUBLIC_ORIGIN) return error("ORIGIN_DENIED", 403);
    // Do not accept arbitrary providers or redirect URLs from the browser.
    const headers = new Headers(request.headers);
    headers.set("Content-Type", "application/json");
    return auth.handler(new Request(request.url, { method: "POST", headers, body: JSON.stringify({
      provider: "google", disableRedirect: true, callbackURL: PUBLIC_ORIGIN + "/",
      errorCallbackURL: PUBLIC_ORIGIN + "/login?auth_error=google",
    }) }));
  }
  if (path === "/api/auth/request-password-reset" && request.method === "POST") {
    if (!env.BETTER_AUTH_API_KEY) return error("EMAIL_NOT_CONFIGURED", 503);
    const reader = request.body?.getReader();
    if (!reader) return error("INVALID_REQUEST", 400);
    let size = 0, text = "";
    const decoder = new TextDecoder();
    for (;;) {
      const { done, value } = await reader.read();
      if (done) break;
      size += value.length;
      if (size > 2048) { await reader.cancel(); return error("INVALID_REQUEST", 400); }
      text += decoder.decode(value, { stream: true });
    }
    text += decoder.decode();
    let body: { email?: unknown };
    try { body = JSON.parse(text) as typeof body; } catch { return error("INVALID_REQUEST", 400); }
    if (!body || typeof body.email !== "string" || body.email.length > 254)
      return error("INVALID_REQUEST", 400);
    const headers = new Headers(request.headers);
    headers.set("Content-Type", "application/json");
    return auth.handler(new Request(request.url, { method: "POST", headers, body: JSON.stringify({
      email: body.email.trim(), redirectTo: PUBLIC_ORIGIN + "/reset-password",
    }) }));
  }
  // These GET endpoints are reached through the canonical public Pages callback proxy.
  if (request.method === "GET" && (path === "/api/auth/callback/google" ||
      /^\/api\/auth\/reset-password\/[A-Za-z0-9_-]+$/.test(path))) {
    if (path === "/api/auth/callback/google" && !googleEnabled(env)) return error("GOOGLE_NOT_CONFIGURED", 503);
    if (path.startsWith("/api/auth/reset-password/")) {
      const url = new URL(request.url);
      url.search = "";
      url.searchParams.set("callbackURL", PUBLIC_ORIGIN + "/reset-password");
      return auth.handler(new Request(url, request));
    }
    return auth.handler(request);
  }
  const routes: Record<string, string> = {
    "/api/auth/sign-in/email": "POST", "/api/auth/sign-out": "POST",
    "/api/auth/reset-password": "POST",
  };
  if (routes[path] !== request.method) return error("NOT_FOUND", 404);
  const response = await auth.handler(request);
  return path === "/api/auth/sign-in/email" ? cookieOnly(response) : response;
}
