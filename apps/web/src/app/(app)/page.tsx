"use client";

import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useTaskEvents, type CoreEvent } from "@/lib/events";
import { Speaker, usePushToTalk, voiceSupport } from "@/lib/voice";
import { TERMINAL, type Confirmation, type Conversation, type Message, type Task, type TaskStatus, type Turn } from "@/lib/types";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { ErrorNote } from "@/components/ui";

const ACTIVE_KEY = "kruggar.activeConversation";
const POLL_MS = 2500;

type LiveTask = { id: string; status: TaskStatus };

const WORKING_LABEL: Partial<Record<TaskStatus, string>> = {
  queued: "Queued…",
  understanding: "Thinking…",
  planning: "Thinking…",
  executing: "Running a tool…",
  verifying: "Checking the result…",
};

/** Still running with nothing asked of the user. */
function isWorking(t: LiveTask | null): t is LiveTask {
  return !!t && t.status in WORKING_LABEL;
}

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
  // The conversation's latest task while it runs (core works on it in the background).
  const [liveTask, setLiveTask] = useState<LiveTask | null>(null);
  // Reply text streamed for the live task, shown until the stored message arrives.
  const [streamed, setStreamed] = useState<{ taskId: string; text: string } | null>(null);
  const [retryNote, setRetryNote] = useState<string | null>(null);
  const [cancelling, setCancelling] = useState(false);
  const bottom = useRef<HTMLDivElement>(null);
  const reloadTimer = useRef<ReturnType<typeof setTimeout> | undefined>(undefined);
  // Voice: the task whose reply is read aloud (only voice turns are), and the speaker doing it.
  const speaker = useRef<Speaker | null>(null);
  const voiceTask = useRef<string | null>(null);
  const [canTalk, setCanTalk] = useState(false); // known only in the browser, so set after mount
  useEffect(() => setCanTalk(voiceSupport().stt), []);
  const ptt = usePushToTalk((heard) => submit(heard, "voice"), () => bargeIn());

  /** Silence Kruggar (pressing the mic or sending something new interrupts it). */
  function bargeIn() {
    speaker.current?.stop();
    speaker.current = null;
    voiceTask.current = null;
  }

  function speakerFor(taskId: string): Speaker | null {
    return voiceTask.current === taskId ? speaker.current : null;
  }

  /** A voice task reached a resting state: say whatever is left, or the stored reply if nothing streamed. */
  function finishSpeaking(taskId: string, status: TaskStatus, summary: string | null) {
    const sp = speakerFor(taskId);
    if (!sp) return;
    sp.flush();
    if (!sp.spoke && status !== "awaiting_confirmation") {
      sp.say(summary ?? (status === "failed" ? "Sorry, that didn't work." : ""));
    }
    if (TERMINAL.includes(status)) voiceTask.current = null;
  }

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
    const mine = tasks.filter((t) => t.conversation_id === id); // newest first
    const taskIds = new Set(mine.map((t) => t.id));
    setMessages(msgs);
    setPending(confs.filter((c) => taskIds.has(c.task_id)));
    setLiveTask(mine[0] ? { id: mine[0].id, status: mine[0].status } : null);
    if (!mine[0] || !(mine[0].status in WORKING_LABEL)) setStreamed(null);
  }, []);

  /** Coalesces bursts of events (one commit can announce several rows) into one refetch. */
  const reloadSoon = useCallback((id: string) => {
    clearTimeout(reloadTimer.current);
    reloadTimer.current = setTimeout(() => {
      loadThread(id).catch(() => {});
    }, 150);
  }, [loadThread]);

  const live = useTaskEvents((e: CoreEvent | { type: "connected" }) => {
    if (e.type === "connected") {
      if (activeId) reloadSoon(activeId);
      return;
    }
    if (e.type === "task.updated") {
      const t = e.task;
      if (t.conversation_id !== activeId) {
        if (TERMINAL.includes(t.status)) loadConversations().catch(() => {});
        return;
      }
      setLiveTask((cur) => (!cur || cur.id === t.id || t.status === "queued" ? { id: t.id, status: t.status } : cur));
      if (t.status !== "planning") setRetryNote(null);
      if (!(t.status in WORKING_LABEL)) {
        finishSpeaking(t.id, t.status, t.summary);
        reloadSoon(t.conversation_id);
        loadConversations().catch(() => {});
        if (t.status === "failed" && t.error) setError(`Task failed: ${t.error}`);
      }
    } else if (e.type === "message.created") {
      if (e.message.conversation_id !== activeId) return;
      if (e.message.role === "assistant") setStreamed(null);
      reloadSoon(activeId);
    } else if (e.type === "confirmation.created") {
      const sp = speakerFor(e.confirmation.task_id);
      if (sp) {
        sp.flush();
        sp.say(`I need your approval first: ${e.confirmation.summary}`);
      }
      if (activeId) reloadSoon(activeId);
    } else if (e.type === "reply.delta") {
      if (e.conversation_id !== activeId) return;
      setStreamed((cur) => ({ taskId: e.task_id, text: (cur?.taskId === e.task_id ? cur.text : "") + e.delta }));
      speakerFor(e.task_id)?.feed(e.delta);
    } else if (e.type === "task.retrying") {
      if (liveTask?.id === e.task_id) {
        setStreamed(null);
        setRetryNote(`The reasoning service hiccupped; retrying in ${e.delay_s}s (attempt ${e.attempt + 1}).`);
      }
    }
  });

  // Without the socket, poll the running task so the page still finishes the turn.
  useEffect(() => {
    if (live || !activeId || !isWorking(liveTask)) return;
    const id = activeId;
    const taskId = liveTask.id;
    const timer = setInterval(async () => {
      const t = await api<Task>(`tasks/${taskId}`).catch(() => null);
      if (t && t.status !== liveTask.status) {
        if (!(t.status in WORKING_LABEL)) finishSpeaking(t.id, t.status, t.summary);
        loadThread(id).catch(() => {});
      }
    }, POLL_MS);
    return () => clearInterval(timer);
  }, [live, activeId, liveTask, loadThread]);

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
  }, [messages, pending, sending, outgoing, streamed, liveTask]);

  async function afterTurn(id: string, turn?: Turn) {
    // With workers the turn comes back queued and finishes later (events or polling);
    // inline it comes back finished. Either way, show what is stored now.
    // Events for this task can arrive before the POST returns; don't roll them back to "queued".
    if (turn) setLiveTask((cur) => (cur?.id === turn.task.id ? cur : { id: turn.task.id, status: turn.task.status }));
    await Promise.all([loadThread(id), loadConversations()]);
    if (turn?.task.status === "failed" && turn.task.error) setError(`Task failed: ${turn.task.error}`);
  }

  async function cancel() {
    if (!liveTask || !activeId) return;
    setCancelling(true);
    try {
      await api<Task>(`tasks/${liveTask.id}/cancel`, { method: "POST" });
      setStreamed(null);
      await loadThread(activeId);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "could not cancel");
    } finally {
      setCancelling(false);
    }
  }

  function send(e: React.FormEvent) {
    e.preventDefault();
    submit(text.trim(), "text");
  }

  async function submit(body: string, channel: "text" | "voice") {
    if (!body || sending) return;
    bargeIn();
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
      if (channel === "text") setText("");
      setStreamed(null);
      setRetryNote(null);
      const turn = await api<Turn>(`conversations/${id}/messages`, { method: "POST", body: { text: body, channel } });
      if (channel === "voice") {
        speaker.current = new Speaker();
        voiceTask.current = turn.task.id;
        // Inline mode (no worker) returns the finished reply instead of streaming it.
        if (!(turn.task.status in WORKING_LABEL)) finishSpeaking(turn.task.id, turn.task.status, turn.reply);
      }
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
              <ConfirmationCard confirmation={c} onDecided={(t) => {
                if (speaker.current) speaker.current.spoke = false; // speak the outcome, not just the approval prompt
                if (activeId) afterTurn(activeId, t);
              }} />
            </div>
          ))}
          {streamed && isWorking(liveTask) && streamed.taskId === liveTask.id && (
            <div className="max-w-xl">
              <p className="whitespace-pre-wrap rounded-2xl bg-line/60 px-4 py-2 text-sm" data-testid="streaming-reply">
                {streamed.text}<span className="ml-0.5 animate-pulse">▍</span>
              </p>
            </div>
          )}
          {(sending || isWorking(liveTask)) && (
            <div className="flex items-center gap-3 text-sm text-muted" data-testid="task-status">
              <span>{sending && !isWorking(liveTask) ? "Sending…" : WORKING_LABEL[liveTask!.status]}</span>
              {isWorking(liveTask) && (
                <button className="btn-ghost px-3 py-1 text-xs" onClick={cancel} disabled={cancelling}>
                  {cancelling ? "Cancelling…" : "Cancel"}
                </button>
              )}
            </div>
          )}
          {ptt.state === "listening" && (
            <div className="flex justify-end" data-testid="listening">
              <p className="max-w-xl whitespace-pre-wrap rounded-2xl border border-accent px-4 py-2 text-sm text-muted">
                {ptt.interim || "Listening…"}
              </p>
            </div>
          )}
          {retryNote && isWorking(liveTask) && <p className="text-xs text-amber-700 dark:text-amber-400">{retryNote}</p>}
          <div ref={bottom} />
        </div>
        <div className="space-y-2 border-t border-line p-3">
          <ErrorNote error={error ?? ptt.error} />
          <form onSubmit={send} className="flex gap-2">
            <textarea className="input min-h-11 resize-none" rows={1} placeholder="Message Kruggar" value={text}
                      maxLength={8000} aria-label="Message"
                      onChange={(e) => setText(e.target.value)}
                      onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
            {canTalk && (
              <button type="button" data-testid="mic"
                      className={ptt.state === "listening" ? "btn-primary animate-pulse" : "btn-ghost"}
                      aria-label={ptt.state === "listening" ? "Stop listening" : "Talk to Kruggar"}
                      aria-pressed={ptt.state === "listening"} disabled={sending}
                      onClick={() => (ptt.state === "listening" ? ptt.stop() : ptt.start())}>
                <MicIcon />
              </button>
            )}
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

function MicIcon() {
  return (
    <svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth="2"
         strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
      <rect x="9" y="3" width="6" height="11" rx="3" />
      <path d="M5 11a7 7 0 0 0 14 0M12 18v3" />
    </svg>
  );
}
