"use client";

import { useEffect, useRef, useState } from "react";
import { api } from "@/lib/api";
import type { TaskStatus } from "@/lib/types";

/** Mirrors services/core/kruggar/events.py. */
export type CoreEvent =
  | { type: "task.updated"; task: { id: string; conversation_id: string; status: TaskStatus; summary: string | null; error: string | null } }
  | { type: "task.retrying"; task_id: string; attempt: number; delay_s: number; reason: string }
  | { type: "message.created"; message: { id: string; conversation_id: string; task_id: string | null; seq: number; role: string } }
  | { type: "confirmation.created"; confirmation: { id: string; task_id: string; summary: string } }
  | { type: "reply.delta"; task_id: string; conversation_id: string; delta: string };

/**
 * Live events from core. Gets a one-minute ticket through the authenticated proxy, opens the
 * socket straight to core, and reconnects with backoff. `onEvent` also gets {type: "connected"}
 * after every (re)connect, the cue to refetch whatever may have been missed while disconnected.
 * Returns whether the socket is open, so callers can poll while it isn't.
 */
export function useTaskEvents(onEvent: (e: CoreEvent | { type: "connected" }) => void): boolean {
  const handler = useRef(onEvent);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    handler.current = onEvent;
  });

  useEffect(() => {
    let ws: WebSocket | null = null;
    let stopped = false;
    let retry = 0;
    let timer: ReturnType<typeof setTimeout> | undefined;

    async function connect() {
      if (stopped) return;
      try {
        const [{ url }, { ticket }] = await Promise.all([
          fetch("/api/events").then((r) => r.json() as Promise<{ url: string }>),
          api<{ ticket: string }>("ws-ticket", { method: "POST" }),
        ]);
        if (stopped) return;
        ws = new WebSocket(`${url}?ticket=${encodeURIComponent(ticket)}`);
      } catch {
        return schedule();
      }
      ws.onmessage = (m) => {
        const e = JSON.parse(m.data);
        if (e.type === "hello") {
          retry = 0;
          setOpen(true);
          handler.current({ type: "connected" });
        } else if (e.type !== "ping" && e.type !== "pong") {
          handler.current(e);
        }
      };
      ws.onclose = () => {
        setOpen(false);
        schedule();
      };
    }

    function schedule() {
      if (stopped) return;
      const delay = Math.min(30_000, 1000 * 2 ** retry++);
      timer = setTimeout(connect, delay);
    }

    connect();
    return () => {
      stopped = true;
      clearTimeout(timer);
      if (ws) {
        ws.onclose = null;
        ws.close();
      }
    };
  }, []);

  return open;
}
