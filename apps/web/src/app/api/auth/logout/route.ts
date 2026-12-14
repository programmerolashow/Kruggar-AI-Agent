import { NextResponse, type NextRequest } from "next/server";
import { ACCESS_COOKIE, clearTokenCookies, coreFetch, REFRESH_COOKIE } from "@/lib/core";

export async function POST(request: NextRequest) {
  const access = request.cookies.get(ACCESS_COOKIE)?.value;
  const refresh = request.cookies.get(REFRESH_COOKIE)?.value;
  if (access && refresh) {
    // Best effort: revoke the session in core. Cookies are cleared either way.
    await coreFetch("/v1/auth/logout", { method: "POST", token: access, body: JSON.stringify({ refresh_token: refresh }) });
  }
  const res = NextResponse.json({ ok: true });
  clearTokenCookies(res);
  return res;
}
