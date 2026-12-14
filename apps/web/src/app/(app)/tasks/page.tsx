"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { TERMINAL, type Task, type TaskDetail } from "@/lib/types";
import { Badge, ErrorNote, PageHeader, RiskBadge, when } from "@/components/ui";

export default function TasksPage() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [selected, setSelected] = useState<string | null>(null);
  const [detail, setDetail] = useState<TaskDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    const list = await api<Task[]>("tasks");
    setTasks(list);
    setLoaded(true);
    return list;
  }, []);

  useEffect(() => {
    // Read ?task= directly so the page needs no Suspense boundary for useSearchParams.
    const fromUrl = new URLSearchParams(window.location.search).get("task");
    load()
      .then((list) => setSelected(fromUrl ?? list[0]?.id ?? null))
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load tasks"));
  }, [load]);

  useEffect(() => {
    if (!selected) {
      setDetail(null);
      return;
    }
    window.history.replaceState(null, "", `/tasks?task=${selected}`);
    api<TaskDetail>(`tasks/${selected}`).then(setDetail)
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load task"));
  }, [selected]);

  async function cancel(id: string) {
    setBusy(true);
    setError(null);
    try {
      await api<Task>(`tasks/${id}/cancel`, { method: "POST" });
      await load();
      setDetail(await api<TaskDetail>(`tasks/${id}`));
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "cancel failed");
    } finally {
      setBusy(false);
    }
  }

  return (
    <>
      <PageHeader title="Tasks">
        <button className="btn-ghost" onClick={() => load().catch(() => {})}>Refresh</button>
      </PageHeader>
      <ErrorNote error={error} />
      <div className="mt-4 grid grid-cols-1 gap-4 md:grid-cols-[20rem_1fr]">
        <ul className="card max-h-[70vh] divide-y divide-line overflow-y-auto" aria-label="Tasks">
          {tasks.map((t) => (
            <li key={t.id}>
              <button onClick={() => setSelected(t.id)}
                      className={`w-full space-y-1 px-4 py-3 text-left ${t.id === selected ? "bg-line/70" : "hover:bg-line/40"}`}>
                <p className="line-clamp-2 text-sm">{t.instruction}</p>
                <div className="flex items-center justify-between gap-2">
                  <Badge value={t.status} />
                  <span className="text-xs text-muted">{when(t.created_at)}</span>
                </div>
              </button>
            </li>
          ))}
          {tasks.length === 0 && <li className="px-4 py-3 text-sm text-muted">{loaded ? "No tasks yet. Send Kruggar a message." : "Loading…"}</li>}
        </ul>

        <section className="card p-5">
          {!detail || detail.id !== selected ? <p className="text-sm text-muted">{selected ? "Loading…" : loaded ? "Select a task." : "Loading…"}</p> : (
            <div className="space-y-5">
              <div className="flex items-start justify-between gap-4">
                <div className="space-y-2">
                  <p className="font-medium">{detail.instruction}</p>
                  <div className="flex flex-wrap items-center gap-2 text-xs text-muted">
                    <Badge value={detail.status} />
                    <span>Started {when(detail.created_at)}</span>
                    {detail.completed_at && <span>· Finished {when(detail.completed_at)}</span>}
                  </div>
                </div>
                {!TERMINAL.includes(detail.status) && (
                  <button className="btn-danger" disabled={busy} onClick={() => cancel(detail.id)}>Cancel task</button>
                )}
              </div>
              {detail.summary && <p className="rounded-xl bg-line/50 px-3 py-2 text-sm">{detail.summary}</p>}
              {detail.error && <ErrorNote error={detail.error} />}

              <ol className="relative space-y-4 border-l border-line pl-5" aria-label="Steps">
                {detail.steps.length === 0 && <li className="text-sm text-muted">No tool steps: Kruggar answered directly.</li>}
                {detail.steps.map((s) => (
                  <li key={s.id} className="relative">
                    <span className="absolute -left-[1.6rem] top-1.5 h-2.5 w-2.5 rounded-full bg-accent" />
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="font-mono text-sm">{s.seq}. {s.tool_name}</span>
                      <Badge value={s.status} />
                      <RiskBadge level={s.risk_level} />
                      {s.verified !== null && (
                        <span className={`text-xs ${s.verified ? "text-emerald-700 dark:text-emerald-400" : "text-red-700 dark:text-red-400"}`}>
                          {s.verified ? "✓ verified" : "✗ not verified"}
                        </span>
                      )}
                    </div>
                    {s.verification_detail && <p className="mt-1 text-xs text-muted">{s.verification_detail}</p>}
                    {s.error && <p className="mt-1 text-xs text-red-700 dark:text-red-400">{s.error}</p>}
                    <details className="mt-1 text-xs text-muted">
                      <summary className="cursor-pointer">Arguments and result</summary>
                      <pre className="mt-1 overflow-x-auto whitespace-pre-wrap font-mono">
                        {JSON.stringify({ arguments: s.arguments, result: s.result }, null, 2)}
                      </pre>
                    </details>
                    <p className="mt-1 text-xs text-muted">{when(s.started_at)}{s.finished_at && ` → ${when(s.finished_at)}`}</p>
                  </li>
                ))}
              </ol>
            </div>
          )}
        </section>
      </div>
    </>
  );
}
