// Public, narrowly scoped OAuth and reset-link callbacks. Never proxy arbitrary URLs.
interface Context {
  request: Request;
  params: { path?: string | string[] };
}

const PUBLIC_ORIGIN = "https://axiara-workspace.pages.dev";
const API_ORIGIN = "https://axiara-api.sathwikkumar271.workers.dev";

export async function onRequest({ request, params }: Context): Promise<Response> {
  const source = new URL(request.url);
  const parts = Array.isArray(params.path) ? params.path : [params.path ?? ""];
  const google = parts.length === 2 && parts[0] === "callback" && parts[1] === "google";
  const reset = parts.length === 2 && parts[0] === "reset-password" && /^[A-Za-z0-9_-]{16,256}$/.test(parts[1]);
  const verify = parts.length === 1 && parts[0] === "verify-email";
  if (request.method !== "GET" || source.origin !== PUBLIC_ORIGIN || (!google && !reset && !verify))
    return Response.json({ reason_code: "NOT_FOUND" }, { status: 404 });
  const target = new URL("/api/auth/" + parts.map(encodeURIComponent).join("/"), API_ORIGIN);
  if (google) target.search = source.search;
  else if (verify) {
    const token = source.searchParams.get("token");
    if (!token || !/^[A-Za-z0-9_.-]{20,2048}$/.test(token))
      return Response.json({ reason_code: "INVALID_TOKEN" }, { status: 400 });
    target.searchParams.set("token", token);
    target.searchParams.set("callbackURL", PUBLIC_ORIGIN + "/ask");
  } else target.searchParams.set("callbackURL", PUBLIC_ORIGIN + "/reset-password");
  const headers = new Headers();
  const cookies = (request.headers.get("Cookie") ?? "").split(";").map(c => c.trim())
    .filter(c => /^(?:__Secure-|__Host-)?better-auth[.\w-]*=/.test(c));
  if (cookies.length) headers.set("Cookie", cookies.join("; "));
  const response = await fetch(target, { headers, redirect: "manual" });
  const outgoing = new Headers(response.headers);
  outgoing.set("Cache-Control", "no-store");
  outgoing.set("Referrer-Policy", "no-referrer");
  outgoing.set("X-Content-Type-Options", "nosniff");
  outgoing.set("X-Frame-Options", "DENY");
  const location = outgoing.get("Location");
  if (location) {
    let redirect: URL;
    try { redirect = new URL(location, PUBLIC_ORIGIN); }
    catch { redirect = new URL("/login?auth_error=google", PUBLIC_ORIGIN); }
    if (redirect.origin !== PUBLIC_ORIGIN || redirect.pathname.startsWith("/api/auth/"))
      redirect = new URL(google ? "/login?auth_error=google" : verify ? "/ask?auth_error=verification" : "/reset-password?error=INVALID_TOKEN", PUBLIC_ORIGIN);
    if (verify && redirect.searchParams.has("error"))
      redirect = new URL("/ask?auth_error=verification", PUBLIC_ORIGIN);
    outgoing.set("Location", redirect.toString());
  }
  return new Response(response.body, { status: response.status, headers: outgoing });
}
