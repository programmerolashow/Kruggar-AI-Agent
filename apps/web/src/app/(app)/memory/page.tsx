"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Memory } from "@/lib/types";
import { ErrorNote, PageHeader, when } from "@/components/ui";

const KINDS = ["fact", "preference", "routine", "contact", "project"] as const;

export default function MemoryPage() {
  const [items, setItems] = useState<Memory[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [content, setContent] = useState("");
  const [kind, setKind] = useState<(typeof KINDS)[number]>("fact");
  const [busy, setBusy] = useState(false);
  const [confirmId, setConfirmId] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<Memory[]>("memories").then((m) => { setItems(m); setLoaded(true); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load memories"));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    if (!content.trim()) return;
    setBusy(true);
    setError(null);
    try {
      await api<Memory>("memories", { method: "POST", body: { content: content.trim(), kind } });
      setContent("");
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "could not save");
    } finally {
      setBusy(false);
    }
  }

  async function remove(id: string) {
    setError(null);
    try {
      await api<void>(`memories/${id}`, { method: "DELETE" });
      setConfirmId(null);
      load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "could not delete");
    }
  }

  return (
    <>
      <PageHeader title="Memory" />
      <p className="-mt-4 mb-6 text-sm text-muted">What Kruggar remembers about you. Stored encrypted; delete anything you don’t want kept.</p>
      <form onSubmit={add} className="card mb-6 flex flex-col gap-2 p-4 sm:flex-row">
        <input className="input" placeholder="e.g. I prefer meetings after 10am" value={content} maxLength={2000}
               onChange={(e) => setContent(e.target.value)} aria-label="New memory" />
        <select className="input sm:w-40" value={kind} onChange={(e) => setKind(e.target.value as typeof kind)} aria-label="Kind">
          {KINDS.map((k) => <option key={k} value={k}>{k}</option>)}
        </select>
        <button className="btn-primary" disabled={busy || !content.trim()}>Add</button>
      </form>
      <ErrorNote error={error} />
      <ul className="card mt-4 divide-y divide-line">
        {items.map((m) => (
          <li key={m.id} className="flex items-start justify-between gap-4 px-4 py-3">
            <div className="space-y-1">
              <p className="text-sm">{m.content}</p>
              <p className="text-xs text-muted">{m.kind} · {m.source.replaceAll("_", " ")} · {when(m.created_at)}</p>
            </div>
            {confirmId === m.id ? (
              <div className="flex shrink-0 gap-2">
                <button className="btn-danger" onClick={() => remove(m.id)}>Delete</button>
                <button className="btn-ghost" onClick={() => setConfirmId(null)}>Keep</button>
              </div>
            ) : (
              <button className="btn-ghost shrink-0" onClick={() => setConfirmId(m.id)}>Forget</button>
            )}
          </li>
        ))}
        {items.length === 0 && <li className="px-4 py-3 text-sm text-muted">{loaded ? "No memories yet." : "Loading…"}</li>}
      </ul>
    </>
  );
}
