import { NextResponse, type NextRequest } from "next/server";
import { clearTokenCookies, REFRESH_COOKIE } from "@/lib/core";
import { issueTokens } from "@/lib/auth-route";

/**
 * Rotate the refresh token. Core revokes every session if a rotated token is reused, so the
 * browser calls this through a single-flight promise (see lib/api.ts) — never in parallel.
 */
export async function POST(request: NextRequest) {
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (!refresh) {
    const res = NextResponse.json({ detail: "not signed in" }, { status: 401 });
    clearTokenCookies(res);
    return res;
  }
  const res = await issueTokens("/v1/auth/refresh", { refresh_token: refresh }, request);
  if (res.status === 401) clearTokenCookies(res);
  return res;
}
