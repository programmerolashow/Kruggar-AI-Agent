"use client";

import { useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Confirmation, Turn } from "@/lib/types";
import { Badge, ErrorNote, when } from "./ui";

/**
 * Approve or decline one paused step. Critical (risk 3) steps need step-up: the user re-enters
 * their password, core issues a short-lived step-up token, and the decision carries it.
 */
export function ConfirmationCard({ confirmation, onDecided }: { confirmation: Confirmation; onDecided: (t: Turn) => void }) {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [askPassword, setAskPassword] = useState(false);
  const [password, setPassword] = useState("");
  const c = confirmation;
  const pending = c.status === "pending";
  const expired = pending && new Date(c.expires_at).getTime() < Date.now();

  async function decide(approve: boolean) {
    setError(null);
    if (approve && c.requires_step_up && !askPassword) {
      setAskPassword(true);
      return;
    }
    setBusy(true);
    try {
      let step_up_token: string | undefined;
      if (approve && c.requires_step_up) {
        const s = await api<{ step_up_token: string }>("auth/step-up", { method: "POST", body: { password } });
        step_up_token = s.step_up_token;
      }
      const turn = await api<Turn>(`confirmations/${c.id}/decision`, { method: "POST", body: { approve, step_up_token } });
      setPassword("");
      setAskPassword(false);
      onDecided(turn);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "something went wrong");
    } finally {
      setBusy(false);
    }
  }

  return (
    <div className="card border-amber-300 p-4 dark:border-amber-900" data-testid="confirmation-card">
      <div className="mb-2 flex items-center justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-wide text-amber-700 dark:text-amber-400">
          {!pending || expired ? "Approval request" : c.requires_step_up ? "Needs approval + password" : "Needs your approval"}
        </span>
        <Badge value={expired ? "expired" : c.status} />
      </div>
      <p className="mb-3 text-sm">{c.summary}</p>
      {pending && !expired ? (
        <div className="space-y-3">
          {askPassword && (
            <form onSubmit={(e) => { e.preventDefault(); decide(true); }} className="space-y-2">
              <label className="block text-xs text-muted" htmlFor={`pw-${c.id}`}>Re-enter your password to approve this critical action</label>
              <input id={`pw-${c.id}`} type="password" autoFocus className="input" value={password}
                     onChange={(e) => setPassword(e.target.value)} autoComplete="current-password" />
            </form>
          )}
          <div className="flex gap-2">
            <button className="btn-primary" disabled={busy || (askPassword && !password)} onClick={() => decide(true)}>
              {askPassword ? "Confirm and approve" : "Approve"}
            </button>
            <button className="btn-ghost" disabled={busy} onClick={() => decide(false)}>Decline</button>
          </div>
          <p className="text-xs text-muted">Expires {when(c.expires_at)}</p>
        </div>
      ) : (
        <p className="text-xs text-muted">Decided {when(c.decided_at)}</p>
      )}
      <div className="mt-2"><ErrorNote error={error} /></div>
    </div>
  );
}
