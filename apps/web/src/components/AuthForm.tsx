"use client";

import Link from "next/link";
import { useState } from "react";
import { authPost, ApiError } from "@/lib/api";
import { ErrorNote } from "./ui";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [name, setName] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const register = mode === "register";

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true);
    setError(null);
    try {
      await authPost(mode, register ? { email, password, display_name: name } : { email, password });
      window.location.href = "/";
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "something went wrong");
      setBusy(false);
    }
  }

  return (
    <div className="flex flex-1 items-center justify-center px-4 py-16">
      <form onSubmit={submit} className="card w-full max-w-sm space-y-4 p-6">
        <div>
          <h1 className="text-xl font-semibold tracking-tight">{register ? "Create your Kruggar account" : "Sign in to Kruggar"}</h1>
          <p className="mt-1 text-sm text-muted">Control Center</p>
        </div>
        {register && (
          <div className="space-y-1">
            <label htmlFor="name" className="text-sm">Name (optional)</label>
            <input id="name" className="input" value={name} onChange={(e) => setName(e.target.value)} maxLength={120} />
          </div>
        )}
        <div className="space-y-1">
          <label htmlFor="email" className="text-sm">Email</label>
          <input id="email" type="email" required className="input" value={email}
                 onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
        </div>
        <div className="space-y-1">
          <label htmlFor="password" className="text-sm">Password</label>
          <input id="password" type="password" required className="input" value={password}
                 minLength={register ? 10 : undefined} onChange={(e) => setPassword(e.target.value)}
                 autoComplete={register ? "new-password" : "current-password"} />
          {register && <p className="text-xs text-muted">At least 10 characters.</p>}
        </div>
        <ErrorNote error={error} />
        <button type="submit" className="btn-primary w-full" disabled={busy}>
          {busy ? "Please wait…" : register ? "Create account" : "Sign in"}
        </button>
        <p className="text-center text-sm text-muted">
          {register ? <>Have an account? <Link className="text-accent" href="/login">Sign in</Link></>
                    : <>New here? <Link className="text-accent" href="/register">Create an account</Link></>}
        </p>
      </form>
    </div>
  );
}
