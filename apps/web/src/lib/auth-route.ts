import "server-only";
import { NextResponse } from "next/server";
import { coreFetch, isHttps, setTokenCookies, type TokenPair } from "./core";

/** Call a core auth endpoint that returns a TokenPair; on success set cookies and return {ok:true}. */
export async function issueTokens(path: string, body: unknown, request: Request): Promise<NextResponse> {
  const forwardHeaders = request.headers;
  const headers = new Headers();
  const ua = forwardHeaders.get("user-agent");
  if (ua) headers.set("User-Agent", ua);
  const res = await coreFetch(path, { method: "POST", body: JSON.stringify(body), headers });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) return NextResponse.json(data, { status: res.status });
  const out = NextResponse.json({ ok: true });
  setTokenCookies(out, data as TokenPair, isHttps(request.headers, request.url));
  return out;
}
