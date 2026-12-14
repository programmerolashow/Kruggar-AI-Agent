"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import type { Confirmation, Conversation, Message, Task, Turn } from "@/lib/types";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { ErrorNote } from "@/components/ui";

const ACTIVE_KEY = "kruggar.activeConversation";

export default function ChatPage() {
  const [conversations, setConversations] = useState<Conversation[]>([]);
  const [loaded, setLoaded] = useState(false);
  const [activeId, setActiveId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Message[]>([]);
  const [pending, setPending] = useState<Confirmation[]>([]);
  const [text, setText] = useState("");
  const [sending, setSending] = useState(false);
  // The message being sent, shown until the server copy arrives. Kept apart from `messages`
  // so a thread reload mid-send (e.g. when a new conversation becomes active) can't drop it.
  const [outgoing, setOutgoing] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);
  const bottom = useRef<HTMLDivElement>(null);

  const loadConversations = useCallback(async () => {
    const list = await api<Conversation[]>("conversations");
    setConversations(list);
    setLoaded(true);
    return list;
  }, []);

  const loadThread = useCallback(async (id: string) => {
    const [msgs, confs, tasks] = await Promise.all([
      api<Message[]>(`conversations/${id}/messages`),
      api<Confirmation[]>("confirmations?status=pending"),
      api<Task[]>("tasks"),
    ]);
    const taskIds = new Set(tasks.filter((t) => t.conversation_id === id).map((t) => t.id));
    setMessages(msgs);
    setPending(confs.filter((c) => taskIds.has(c.task_id)));
  }, []);

  useEffect(() => {
    loadConversations()
      .then((list) => {
        const saved = localStorage.getItem(ACTIVE_KEY);
        const pick = list.find((c) => c.id === saved)?.id ?? list[0]?.id ?? null;
        setActiveId(pick);
      })
      .catch((e) => setError(e instanceof ApiError ? e.message : "could not load conversations"));
  }, [loadConversations]);

  useEffect(() => {
    if (!activeId) {
      setMessages([]);
      setPending([]);
      return;
    }
    localStorage.setItem(ACTIVE_KEY, activeId);
    loadThread(activeId).catch((e) => setError(e instanceof ApiError ? e.message : "could not load messages"));
  }, [activeId, loadThread]);

  useEffect(() => {
    // Block body: newer browsers return a Promise from scrollIntoView, which React would treat as a cleanup.
    bottom.current?.scrollIntoView({ block: "end" });
  }, [messages, pending, sending, outgoing]);

  async function afterTurn(id: string, turn?: Turn) {
    await Promise.all([loadThread(id), loadConversations()]);
    if (turn?.task.status === "failed" && turn.task.error) setError(`Task failed: ${turn.task.error}`);
  }

  async function send(e: React.FormEvent) {
    e.preventDefault();
    const body = text.trim();
    if (!body || sending) return;
    setSending(true);
    setError(null);
    let id = activeId;
    try {
      if (!id) {
        const conv = await api<Conversation>("conversations", { method: "POST" });
        id = conv.id;
        setActiveId(id);
        loadConversations().catch(() => {});
      }
      setOutgoing(body);
      setText("");
      const turn = await api<Turn>(`conversations/${id}/messages`, { method: "POST", body: { text: body } });
      await afterTurn(id, turn);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "message failed");
      if (id) loadThread(id).catch(() => {});
    } finally {
      setOutgoing(null);
      setSending(false);
    }
  }

  async function newConversation() {
    setError(null);
    const conv = await api<Conversation>("conversations", { method: "POST" });
    await loadConversations();
    setActiveId(conv.id);
  }

  return (
    <div className="grid h-[calc(100vh-7.5rem)] grid-cols-1 gap-4 md:grid-cols-[16rem_1fr]">
      <aside className="card hidden flex-col overflow-hidden md:flex">
        <div className="border-b border-line p-3">
          <button className="btn-primary w-full" onClick={newConversation}>New conversation</button>
        </div>
        <ul className="flex-1 overflow-y-auto p-2" aria-label="Conversations">
          {conversations.map((c) => (
            <li key={c.id}>
              <button onClick={() => setActiveId(c.id)}
                      className={`w-full truncate rounded-xl px-3 py-2 text-left text-sm ${c.id === activeId ? "bg-line" : "hover:bg-line/50"}`}>
                {c.title ?? "New conversation"}
              </button>
            </li>
          ))}
          {conversations.length === 0 && <li className="px-3 py-2 text-sm text-muted">{loaded ? "No conversations yet." : "Loading…"}</li>}
        </ul>
      </aside>

      <section className="card flex min-h-0 flex-col">
        <div className="flex-1 space-y-4 overflow-y-auto p-4" aria-live="polite">
          {loaded && messages.length === 0 && !outgoing && (
            <div className="flex h-full flex-col items-center justify-center text-center text-muted">
              <p className="text-lg font-medium text-foreground">Ask Kruggar anything</p>
              <p className="text-sm">Try “Are you there?” or “Remember that I prefer morning meetings.”</p>
            </div>
          )}
          {messages.map((m) => <MessageRow key={m.id} m={m} />)}
          {outgoing && (
            <div className="flex justify-end">
              <p className="max-w-xl whitespace-pre-wrap rounded-2xl bg-accent px-4 py-2 text-sm text-white opacity-80">{outgoing}</p>
            </div>
          )}
          {pending.map((c) => (
            <div key={c.id} className="max-w-xl">
              <ConfirmationCard confirmation={c} onDecided={(t) => activeId && afterTurn(activeId, t)} />
            </div>
          ))}
          {sending && <p className="text-sm text-muted">Kruggar is working…</p>}
          <div ref={bottom} />
        </div>
        <div className="space-y-2 border-t border-line p-3">
          <ErrorNote error={error} />
          <form onSubmit={send} className="flex gap-2">
            <textarea className="input min-h-11 resize-none" rows={1} placeholder="Message Kruggar" value={text}
                      maxLength={8000} aria-label="Message"
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
            <button className="btn-primary" disabled={sending || !text.trim()}>Send</button>
          </form>
        </div>
      </section>
    </div>
  );
}

function MessageRow({ m }: { m: Message }) {
  if (m.role === "system") return null;
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-xl whitespace-pre-wrap rounded-2xl bg-accent px-4 py-2 text-sm text-white">{m.content}</p>
      </div>
    );
  }
  if (m.role === "tool") {
    return (
      <details className="max-w-xl rounded-xl border border-line px-3 py-2 text-xs text-muted">
        <summary className="cursor-pointer">Tool result</summary>
        <pre className="mt-2 overflow-x-auto whitespace-pre-wrap font-mono">{pretty(m.content)}</pre>
      </details>
    );
  }
  return (
    <div className="max-w-xl space-y-2">
      {m.content && <p className="whitespace-pre-wrap rounded-2xl bg-line/60 px-4 py-2 text-sm">{m.content}</p>}
      {m.tool_calls?.map((tc) => (
        <p key={tc.id} className="text-xs text-muted">
          Using <span className="font-mono">{tc.function.name}</span>
          {m.task_id && <> · <Link className="text-accent" href={`/tasks?task=${m.task_id}`}>view task</Link></>}
        </p>
      ))}
    </div>
  );
}

function pretty(s: string | null): string {
  if (!s) return "";
  try {
    return JSON.stringify(JSON.parse(s), null, 2);
  } catch {
    return s;
  }
}
