"use client";

import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense, useCallback, useEffect, useRef, useState } from "react";
import { api, ApiError } from "@/lib/api";
import { useTaskEvents, type CoreEvent } from "@/lib/events";
import { Speaker, usePushToTalk, voiceSupport } from "@/lib/voice";
import { TERMINAL, type Confirmation, type Conversation, type Message, type Task, type TaskStatus, type Turn } from "@/lib/types";
import { ConfirmationCard } from "@/components/ConfirmationCard";
import { useAppNav } from "@/components/AppNav";
import { ArrowUpIcon, ClockIcon, MemoryIcon, MicIcon, SparkIcon, StopIcon } from "@/components/icons";
import { ErrorNote } from "@/components/ui";

const POLL_MS = 2500;

const SUGGESTIONS = [
  { Icon: MemoryIcon, text: "Remember that I prefer morning meetings" },
  { Icon: ClockIcon, text: "What time is it in Lagos right now?" },
  { Icon: SparkIcon, text: "What do you remember about me?" },
];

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

// useSearchParams needs a Suspense boundary (the open conversation lives in the URL: /?c=<id>).
export default function Page() {
  return (
    <Suspense fallback={null}>
      <ChatPage />
    </Suspense>
  );
}

function ChatPage() {
  const router = useRouter();
  const activeId = useSearchParams().get("c");
  const { me, refreshConversations } = useAppNav();
  const loadConversations = refreshConversations;
  const [threadLoaded, setThreadLoaded] = useState(false);
  const textarea = useRef<HTMLTextAreaElement>(null);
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
    setThreadLoaded(true);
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
    setError(null);
    if (!activeId) {
      // New chat: nothing to load.
      setMessages([]);
      setPending([]);
      setLiveTask(null);
      setStreamed(null);
      setThreadLoaded(true);
      return;
    }
    setThreadLoaded(false);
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
        router.replace(`/?c=${id}`);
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

  function pickSuggestion(t: string) {
    setText(t);
    textarea.current?.focus();
  }

  const empty = threadLoaded && !activeId && messages.length === 0 && !outgoing;
  const firstName = me?.display_name?.split(" ")[0];
  const listening = ptt.state === "listening";

  const composer = (
    <form onSubmit={send}
          className="flex w-full flex-col gap-2 rounded-[26px] border border-line bg-surface p-2 pl-4 md:flex-row md:items-end">
      <textarea ref={textarea} className="max-h-48 min-h-10 flex-1 resize-none bg-transparent py-2 text-[15px] outline-none placeholder:text-muted field-sizing-content"
                rows={1} placeholder="Ask Kruggar" value={text} maxLength={8000} aria-label="Message"
                onChange={(e) => setText(e.target.value)}
                onKeyDown={(e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); e.currentTarget.form?.requestSubmit(); } }} />
      <div className="flex items-center justify-end gap-1">
        {canTalk && (
          <button type="button" data-testid="mic"
                  className={listening ? "icon-btn animate-pulse bg-accent text-white hover:bg-accent hover:text-white" : "icon-btn"}
                  aria-label={listening ? "Stop listening" : "Talk to Kruggar"} aria-pressed={listening} disabled={sending}
                  onClick={() => (listening ? ptt.stop() : ptt.start())}>
            <MicIcon />
          </button>
        )}
        {isWorking(liveTask) && !text.trim() ? (
          <button type="button" className="icon-btn bg-foreground text-background hover:bg-foreground hover:text-background"
                  onClick={cancel} disabled={cancelling} aria-label="Stop" title="Stop">
            <StopIcon />
          </button>
        ) : (
          <button className="icon-btn bg-accent text-white hover:bg-accent hover:text-white hover:opacity-90"
                  disabled={sending || !text.trim()} aria-label="Send">
            <ArrowUpIcon />
          </button>
        )}
      </div>
    </form>
  );

  const errorLine = <ErrorNote error={error ?? ptt.error} />;

  if (empty) {
    return (
      <div className="flex min-h-0 flex-1 flex-col px-4 pb-4 md:justify-center md:pb-24">
        <div className="order-1 flex flex-1 items-center justify-center md:flex-none">
          <h1 className="text-center text-2xl font-medium tracking-tight md:text-3xl">
            {firstName ? `What can I do for you, ${firstName}?` : "What can I do for you?"}
          </h1>
        </div>
        <div className="order-3 mx-auto w-full max-w-3xl space-y-2 md:order-2 md:mt-8">
          {listening && <p className="px-4 text-sm text-muted" data-testid="listening">{ptt.interim || "Listening…"}</p>}
          {errorLine}
          {composer}
        </div>
        <ul className="order-2 mx-auto mb-3 w-full max-w-3xl md:order-3 md:mb-0 md:mt-4">
          {SUGGESTIONS.map(({ Icon, text: t }) => (
            <li key={t}>
              <button type="button" onClick={() => pickSuggestion(t)}
                      className="flex w-full items-center gap-3 rounded-xl px-4 py-3 text-left text-[15px] text-foreground/80 hover:bg-line/50">
                <Icon className="size-5 shrink-0 text-muted" /> {t}
              </button>
            </li>
          ))}
        </ul>
      </div>
    );
  }

  return (
    <div className="flex min-h-0 flex-1 flex-col">
      <div className="min-h-0 flex-1 overflow-y-auto" aria-live="polite">
        <div className="mx-auto w-full max-w-3xl space-y-5 px-4 py-4 md:py-6">
          {!threadLoaded && messages.length === 0 && <p className="text-sm text-muted">Loading…</p>}
          {messages.map((m) => <MessageRow key={m.id} m={m} />)}
          {outgoing && (
            <div className="flex justify-end">
              <p className="max-w-[85%] whitespace-pre-wrap rounded-3xl bg-line/80 px-4 py-2.5 text-[15px] opacity-80">{outgoing}</p>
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
            <p className="whitespace-pre-wrap text-[15px] leading-7" data-testid="streaming-reply">
              {streamed.text}<span className="ml-0.5 animate-pulse">▍</span>
            </p>
          )}
          {(sending || isWorking(liveTask)) && (
            <p className="flex items-center gap-2 text-sm text-muted" data-testid="task-status">
              <span className="size-2 animate-pulse rounded-full bg-accent" />
              {sending && !isWorking(liveTask) ? "Sending…" : WORKING_LABEL[liveTask!.status]}
              {isWorking(liveTask) && (
                <button className="ml-1 text-xs underline-offset-2 hover:underline" onClick={cancel} disabled={cancelling}>
                  {cancelling ? "Cancelling…" : "Cancel"}
                </button>
              )}
            </p>
          )}
          {listening && (
            <div className="flex justify-end" data-testid="listening">
              <p className="max-w-[85%] whitespace-pre-wrap rounded-3xl border border-accent px-4 py-2.5 text-[15px] text-muted">
                {ptt.interim || "Listening…"}
              </p>
            </div>
          )}
          {retryNote && isWorking(liveTask) && <p className="text-xs text-amber-700 dark:text-amber-400">{retryNote}</p>}
          <div ref={bottom} />
        </div>
      </div>
      <div className="shrink-0 px-3 pb-3 md:px-4 md:pb-5">
        <div className="mx-auto w-full max-w-3xl space-y-2">
          {errorLine}
          {composer}
          <p className="hidden text-center text-xs text-muted md:block">Kruggar asks before sensitive actions and checks its own work.</p>
        </div>
      </div>
    </div>
  );
}

function MessageRow({ m }: { m: Message }) {
  if (m.role === "system") return null;
  if (m.role === "user") {
    return (
      <div className="flex justify-end">
        <p className="max-w-[85%] whitespace-pre-wrap rounded-3xl bg-line/80 px-4 py-2.5 text-[15px]">{m.content}</p>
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
    <div className="space-y-2">
      {m.content && <p className="whitespace-pre-wrap text-[15px] leading-7">{m.content}</p>}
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
