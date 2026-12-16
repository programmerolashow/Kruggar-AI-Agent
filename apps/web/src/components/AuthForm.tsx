"use client";

import Link from "next/link";
import { useState } from "react";
import { authPost, ApiError } from "@/lib/api";
import { KruggarMark } from "./icons";
import { ErrorNote } from "./ui";

// Product video for the media card (Qorelly's public site, served with CORS *).
const VIDEO_SRC = "https://qorelly.com/videos/teammanagement.mp4";
const VIDEO_POSTER = "https://qorelly.com/videos/teammanagement-poster.webp";

/**
 * Sign-in / sign-up: a form column beside a large rounded media card. The layout fills the viewport
 * on desktop; below lg the card is dropped and the form column scrolls if the screen is short.
 */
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
    <div className="flex min-h-dvh w-full bg-background lg:h-dvh lg:overflow-hidden">
      <section className="flex min-w-0 flex-1 flex-col px-5 py-5 sm:px-8 lg:overflow-y-auto lg:px-12">
        <Link href="/" className="flex items-center gap-2 text-lg font-semibold tracking-tight">
          <KruggarMark className="size-7" /> Kruggar
        </Link>

        <div className="flex flex-1 items-center justify-center py-10">
          <div className="w-full max-w-[26rem]">
            <h1 className="text-balance text-center text-4xl font-semibold leading-[1.1] tracking-tight sm:text-5xl">
              {register ? <>Meet your<br />personal agent</> : <>Your agent,<br />ready when you are</>}
            </h1>
            <p className="mt-4 text-center text-base text-muted sm:text-lg">
              {register
                ? "Kruggar plans the work, asks before anything sensitive, and checks that it got done."
                : "Sign in to pick up your conversations, tasks and approvals."}
            </p>

            <form onSubmit={submit} className="mt-8 space-y-3 rounded-3xl border border-line bg-surface p-5 sm:p-6">
              {register && (
                <input id="name" className="auth-input" placeholder="Your name (optional)" aria-label="Name (optional)"
                       value={name} onChange={(e) => setName(e.target.value)} maxLength={120} autoComplete="name" />
              )}
              <input id="email" type="email" required className="auth-input" placeholder="Enter your email" aria-label="Email"
                     value={email} onChange={(e) => setEmail(e.target.value)} autoComplete="email" />
              <input id="password" type="password" required className="auth-input" aria-label="Password"
                     placeholder={register ? "Create a password (10+ characters)" : "Enter your password"}
                     value={password} minLength={register ? 10 : undefined} onChange={(e) => setPassword(e.target.value)}
                     autoComplete={register ? "new-password" : "current-password"} />
              <ErrorNote error={error} />
              <button type="submit" className="btn-primary h-11 w-full text-[15px]" disabled={busy}>
                {busy ? "Please wait…" : register ? "Create account" : "Continue"}
              </button>
              <p className="pt-1 text-center text-sm text-muted">
                {register ? <>Already have an account? <Link className="text-accent hover:underline" href="/login">Sign in</Link></>
                          : <>New to Kruggar? <Link className="text-accent hover:underline" href="/register">Create an account</Link></>}
              </p>
            </form>
          </div>
        </div>

        <p className="text-center text-xs text-muted lg:text-left">Kruggar Control Center</p>
      </section>

      <aside className="hidden min-w-0 flex-1 p-3 lg:flex">
        <div className="relative w-full overflow-hidden rounded-[28px] border border-line bg-surface">
          <video className="absolute inset-0 size-full object-cover" src={VIDEO_SRC} poster={VIDEO_POSTER}
                 autoPlay muted loop playsInline preload="metadata" aria-hidden="true" />
          <div className="absolute inset-x-0 bottom-0 bg-gradient-to-t from-black/70 to-transparent p-8 pt-24 text-white">
            <p className="text-2xl font-semibold tracking-tight">One assistant across your work</p>
            <p className="mt-1 text-sm text-white/80">Chat or talk, approve what matters, and see every step it takes.</p>
          </div>
        </div>
      </aside>
    </div>
  );
}
