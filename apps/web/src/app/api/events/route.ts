import { connection, NextResponse } from "next/server";
import { CORE_URL } from "@/lib/core";

/**
 * Where the browser opens the live-events WebSocket. Read per request (connection() keeps this
 * route from being prerendered) so one build can point at any core. KRUGGAR_CORE_WS_URL is the
 * browser-reachable core address (ws:// or wss://); by default it is KRUGGAR_CORE_URL with
 * http(s) swapped for ws(s).
 */
export async function GET() {
  await connection();
  const base = (process.env.KRUGGAR_CORE_WS_URL ?? CORE_URL.replace(/^http/, "ws")).replace(/\/$/, "");
  return NextResponse.json({ url: `${base}/v1/ws` });
}
