"use client";

import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Confirmation } from "@/lib/types";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { ErrorNote, PageHeader } from "@/components/ui";

export default function ConfirmationsPage() {
  const [filter, setFilter] = useState<"pending" | "">("pending");
  const [items, setItems] = useState<Confirmation[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(() => {
    // An empty status lists every confirmation, decided ones included.
    api<Confirmation[]>(`confirmations?status=${filter}`).then((c) => { setItems(c); setLoaded(true); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load approvals"));
  }, [filter]);

  useEffect(() => {
    load();
  }, [load]);

  return (
    <>
      <PageHeader title="Approvals">
        <button className={filter === "pending" ? "btn-primary" : "btn-ghost"} onClick={() => setFilter("pending")}>Pending</button>
        <button className={filter === "" ? "btn-primary" : "btn-ghost"} onClick={() => setFilter("")}>All</button>
      </PageHeader>
      <ErrorNote error={error} />
      <div className="grid grid-cols-1 gap-4 md:grid-cols-2">
        {items.map((c) => (
          <div key={c.id} className="space-y-1">
            <ConfirmationCard confirmation={c} onDecided={load} />
            <Link className="px-1 text-xs text-accent" href={`/tasks?task=${c.task_id}`}>View task</Link>
          </div>
        ))}
      </div>
      {items.length === 0 && !error && <p className="text-sm text-muted">{loaded ? "Nothing waiting for your approval." : "Loading…"}</p>}
    </>
  );
}
