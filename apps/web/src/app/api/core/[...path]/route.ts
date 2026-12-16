import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_COOKIE, coreFetch } from "@/lib/core";

/**
 * Authenticated pass-through to core's /v1 API. Attaches the access token from its httpOnly
 * cookie. It does not refresh: a 401 goes back to the browser, which refreshes once and retries.
 * Auth endpoints that issue or revoke tokens go through /api/auth/* instead.
 */
const BLOCKED = new Set(["auth/login", "auth/register", "auth/refresh", "auth/logout"]);

async function forward(request: NextRequest, ctx: RouteContext<"/api/core/[...path]">) {
  const { path } = await ctx.params;
  const joined = path.map(encodeURIComponent).join("/");
  if (BLOCKED.has(joined)) return NextResponse.json({ detail: "not found" }, { status: 404 });

  const token = request.cookies.get(ACCESS_COOKIE)?.value;
  if (!token) return NextResponse.json({ detail: "not authenticated" }, { status: 401 });

  const hasBody = request.method !== "GET" && request.method !== "DELETE";
  const res = await coreFetch(`/v1/${joined}${request.nextUrl.search}`, {
    method: request.method,
    token,
    body: hasBody ? await request.text() : undefined,
  });
  if (res.status === 204) return new NextResponse(null, { status: 204 });
  return new NextResponse(res.body, {
    status: res.status,
    headers: { "Content-Type": res.headers.get("content-type") ?? "application/json" },
  });
}

export { forward as GET, forward as POST, forward as PATCH, forward as DELETE };
