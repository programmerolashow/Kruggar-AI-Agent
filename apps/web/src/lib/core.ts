import "server-only";
import type { NextResponse } from "next/server";

/** Base URL of Kruggar Core. Infrastructure, so an env var; defaults to the local `pnpm core:serve`. */
export const CORE_URL = (process.env.KRUGGAR_CORE_URL ?? "http://127.0.0.1:8000").replace(/\/$/, "");

export const ACCESS_COOKIE = "kr_at";
export const REFRESH_COOKIE = "kr_rt";
const REFRESH_TTL_SECONDS = 60 * 60 * 24 * 30; // matches core's refresh_token_ttl_seconds default

export type TokenPair = { access_token: string; refresh_token: string; expires_in: number };

/** Secure cookies whenever the browser reached us over https (directly or via a TLS-terminating proxy). */
export function isHttps(headers: Headers, url: string): boolean {
  return headers.get("x-forwarded-proto") === "https" || url.startsWith("https:");
}

export function setTokenCookies(res: NextResponse, t: TokenPair, secure: boolean) {
  res.cookies.set(ACCESS_COOKIE, t.access_token, {
    httpOnly: true, sameSite: "lax", secure, path: "/", maxAge: t.expires_in,
  });
  res.cookies.set(REFRESH_COOKIE, t.refresh_token, {
    httpOnly: true, sameSite: "strict", secure, path: "/api/auth", maxAge: REFRESH_TTL_SECONDS,
  });
  // Non-secret marker so proxy.ts can tell a signed-in browser on page routes (the refresh cookie is path-scoped).
  res.cookies.set("kr_session", "1", { httpOnly: true, sameSite: "lax", secure, path: "/", maxAge: REFRESH_TTL_SECONDS });
}

export function clearTokenCookies(res: NextResponse) {
  res.cookies.set(ACCESS_COOKIE, "", { path: "/", maxAge: 0 });
  res.cookies.set(REFRESH_COOKIE, "", { path: "/api/auth", maxAge: 0 });
  res.cookies.set("kr_session", "", { path: "/", maxAge: 0 });
}

/** Forward a request to core. Never throws on HTTP errors; network failure becomes a 502. */
export async function coreFetch(path: string, init: RequestInit & { token?: string } = {}): Promise<Response> {
  const headers = new Headers(init.headers);
  if (init.token) headers.set("Authorization", `Bearer ${init.token}`);
  if (init.body && !headers.has("Content-Type")) headers.set("Content-Type", "application/json");
  try {
    return await fetch(`${CORE_URL}${path}`, { ...init, headers, cache: "no-store" });
  } catch {
    return Response.json({ detail: "Kruggar Core is unreachable" }, { status: 502 });
  }
}
