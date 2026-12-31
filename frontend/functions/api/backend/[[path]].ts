interface PagesContext {
  request: Request;
  env: { API_ORIGIN?: string };
  params: { path?: string | string[] };
}

// Same-origin bridge. Never accept a client-supplied backend URL.
export async function onRequest(context: PagesContext): Promise<Response> {
  const { request, env, params } = context;
  const source = new URL(request.url);
  let origin: URL;
  try { origin = new URL(env.API_ORIGIN ?? "https://axiara-api.sathwikkumar271.workers.dev"); } catch {
    return Response.json({ reason_code: "BACKEND_NOT_CONFIGURED" }, { status: 503 });
  }
  if (origin.protocol !== "https:" || !origin.hostname.endsWith(".workers.dev") || origin.username || origin.password
    || origin.pathname !== "/" || origin.search || origin.hash) {
    return Response.json({ reason_code: "INVALID_BACKEND_ORIGIN" }, { status: 503 });
  }
  if (!["GET", "HEAD", "OPTIONS"].includes(request.method) && request.headers.get("Origin") !== source.origin) {
    return Response.json({ reason_code: "ORIGIN_DENIED" }, { status: 403 });
  }
  const parts = Array.isArray(params.path) ? params.path : [params.path ?? ""];
  if (parts.some((part) => !part || part === "." || part === ".." || part.includes("/"))) {
    return Response.json({ reason_code: "INVALID_PATH" }, { status: 400 });
  }
  const target = new URL("/" + parts.map(encodeURIComponent).join("/"), origin);
  target.search = source.search;
  const headers = new Headers();
  const cookies = (request.headers.get("Cookie") ?? "").split(";").map(c => c.trim())
    .filter(c => /^(?:__Secure-|__Host-)?better-auth[.\w-]*=/.test(c));
  if (cookies.length) headers.set("Cookie", cookies.join("; "));
  for (const name of ["Accept", "Content-Type", "Origin", "X-Workspace-Id", "X-Correlation-Id", "Last-Event-ID", "Idempotency-Key", "If-None-Match"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const response = await fetch(target, {
    method: request.method, headers, redirect: "error",
    body: ["GET", "HEAD"].includes(request.method) ? undefined : request.body,
  });
  const outgoing = new Headers(response.headers);
  outgoing.set("Cache-Control", "no-store");
  outgoing.set("X-Content-Type-Options", "nosniff");
  outgoing.set("X-Frame-Options", "DENY");
  outgoing.set("Referrer-Policy", "no-referrer");
  return new Response(response.body, { status: response.status, headers: outgoing });
}
