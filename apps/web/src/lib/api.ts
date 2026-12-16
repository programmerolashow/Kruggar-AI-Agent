"use client";

export class ApiError extends Error {
  constructor(public status: number, message: string) {
    super(message);
  }
}

let refreshing: Promise<boolean> | null = null;

/** Single-flight refresh: concurrent 401s share one rotation (core treats a reused refresh token as theft). */
function refreshOnce(): Promise<boolean> {
  refreshing ??= fetch("/api/auth/refresh", { method: "POST" })
    .then((r) => r.ok)
    .catch(() => false)
    .finally(() => setTimeout(() => (refreshing = null), 0));
  return refreshing;
}

async function detail(res: Response): Promise<string> {
  const data = await res.json().catch(() => null);
  const d = data?.detail;
  if (typeof d === "string") return d;
  if (Array.isArray(d)) return d.map((e) => e.msg ?? String(e)).join("; ");
  return `request failed (${res.status})`;
}

/** Call core through the /api/core proxy. `path` is relative to /v1, e.g. "conversations". */
export async function api<T>(path: string, init: { method?: string; body?: unknown } = {}): Promise<T> {
  const doFetch = () =>
    fetch(`/api/core/${path}`, {
      method: init.method ?? "GET",
      headers: init.body !== undefined ? { "Content-Type": "application/json" } : undefined,
      body: init.body !== undefined ? JSON.stringify(init.body) : undefined,
    });
  let res = await doFetch();
  if (res.status === 401) {
    if (await refreshOnce()) res = await doFetch();
    if (res.status === 401) {
      window.location.href = "/login";
      throw new ApiError(401, "signed out");
    }
  }
  if (!res.ok) throw new ApiError(res.status, await detail(res));
  return (res.status === 204 ? undefined : await res.json()) as T;
}

export async function authPost(path: "login" | "register" | "logout", body?: unknown): Promise<void> {
  const res = await fetch(`/api/auth/${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body ?? {}),
  });
  if (!res.ok) throw new ApiError(res.status, await detail(res));
}
