"use client";

import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { AuditEvent } from "@/lib/types";
import { ErrorNote, PageHeader, when } from "@/components/ui";

export default function AuditPage() {
  const [events, setEvents] = useState<AuditEvent[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [query, setQuery] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    api<AuditEvent[]>("audit").then((e) => { setEvents(e); setLoaded(true); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load audit log"));
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  const q = query.trim().toLowerCase();
  const shown = q ? events.filter((e) => `${e.action} ${e.actor} ${e.target_type ?? ""}`.toLowerCase().includes(q)) : events;

  return (
    <>
      <PageHeader title="Audit log">
        <input className="input w-56" placeholder="Filter by action" value={query} onChange={(e) => setQuery(e.target.value)}
               aria-label="Filter" />
        <button className="btn-ghost" onClick={load}>Refresh</button>
      </PageHeader>
      <ErrorNote error={error} />
      <div className="card overflow-x-auto">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-xs uppercase tracking-wide text-muted">
            <tr>
              <th className="px-4 py-2 font-medium">When</th>
              <th className="px-4 py-2 font-medium">Actor</th>
              <th className="px-4 py-2 font-medium">Action</th>
              <th className="px-4 py-2 font-medium">Target</th>
              <th className="px-4 py-2 font-medium">Detail</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-line">
            {shown.map((e) => (
              <tr key={e.id} className="align-top">
                <td className="whitespace-nowrap px-4 py-2 text-muted">{when(e.created_at)}</td>
                <td className="px-4 py-2">{e.actor}</td>
                <td className="px-4 py-2 font-mono text-xs">{e.action}</td>
                <td className="px-4 py-2 text-xs text-muted">{e.target_type ? `${e.target_type} ${e.target_id?.slice(0, 8) ?? ""}` : "—"}</td>
                <td className="px-4 py-2 font-mono text-xs text-muted">
                  {Object.keys(e.detail ?? {}).length ? JSON.stringify(e.detail) : "—"}
                </td>
              </tr>
            ))}
            {shown.length === 0 && (
              <tr><td colSpan={5} className="px-4 py-3 text-muted">{loaded ? "No events." : "Loading…"}</td></tr>
            )}
          </tbody>
        </table>
      </div>
    </>
  );
}
