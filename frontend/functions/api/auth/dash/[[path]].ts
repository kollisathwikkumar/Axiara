interface Context {
  request: Request;
  params: { path?: string | string[] };
}

// The Infra dashboard uses signed bearer JWTs, verified by dash() on the Worker.
// Never forward browser cookies or accept a caller-selected upstream.
export async function onRequest({ request, params }: Context): Promise<Response> {
  const authorization = request.headers.get("Authorization");
  if (!authorization || !/^Bearer [A-Za-z0-9._~-]+$/.test(authorization))
    return Response.json({ reason_code: "AUTH_REQUIRED" }, { status: 401 });
  if (!["GET", "POST"].includes(request.method))
    return Response.json({ reason_code: "METHOD_NOT_ALLOWED" }, { status: 405 });
  const parts = Array.isArray(params.path) ? params.path : [params.path ?? ""];
  if (parts.some(p => !p || p === "." || p === ".." || p.includes("/")))
    return Response.json({ reason_code: "INVALID_PATH" }, { status: 400 });
  const target = new URL("https://axiara-api.sathwikkumar271.workers.dev/api/auth/dash/" + parts.map(encodeURIComponent).join("/"));
  target.search = new URL(request.url).search;
  const headers = new Headers({ Authorization: authorization });
  for (const name of ["Content-Type", "Accept", "Origin"]) {
    const value = request.headers.get(name);
    if (value) headers.set(name, value);
  }
  const response = await fetch(target, { method: request.method, headers, redirect: "error",
    body: request.method === "POST" ? request.body : undefined });
  const outgoing = new Headers(response.headers);
  outgoing.delete("Set-Cookie");
  outgoing.set("Cache-Control", "no-store");
  outgoing.set("X-Content-Type-Options", "nosniff");
  outgoing.set("X-Frame-Options", "DENY");
  outgoing.set("Referrer-Policy", "no-referrer");
  return new Response(response.body, { status: response.status, headers: outgoing });
}
