"use client";

/**
 * Voice I/O in the browser (Web Speech API): push-to-talk speech recognition and spoken replies.
 * Recognition is available in Chromium browsers and Safari; synthesis almost everywhere. Callers
 * check `voiceSupport()` and hide what isn't there.
 */

import { useCallback, useEffect, useRef, useState } from "react";

type Recognition = {
  lang: string;
  interimResults: boolean;
  continuous: boolean;
  maxAlternatives: number;
  start(): void;
  stop(): void;
  abort(): void;
  onresult: ((e: { resultIndex: number; results: ArrayLike<ArrayLike<{ transcript: string }> & { isFinal: boolean }> }) => void) | null;
  onerror: ((e: { error: string }) => void) | null;
  onend: (() => void) | null;
};
type RecognitionCtor = new () => Recognition;

function recognitionCtor(): RecognitionCtor | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as { SpeechRecognition?: RecognitionCtor; webkitSpeechRecognition?: RecognitionCtor };
  return w.SpeechRecognition ?? w.webkitSpeechRecognition ?? null;
}

export function voiceSupport(): { stt: boolean; tts: boolean } {
  return { stt: !!recognitionCtor(), tts: typeof window !== "undefined" && "speechSynthesis" in window };
}

/** Text as it should be read aloud: markdown, code and URLs removed. */
export function speakable(text: string): string {
  return text
    .replace(/```[\s\S]*?```/g, " ")
    .replace(/`([^`]*)`/g, "$1")
    .replace(/!\[([^\]]*)\]\([^)]*\)/g, "$1")
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/https?:\/\/\S+/g, "a link")
    .replace(/^\s{0,3}(#{1,6}|>|[-*+]|\d+\.)\s+/gm, "")
    .replace(/[*_~]+/g, "")
    .replace(/\s+/g, " ")
    .trim();
}

/**
 * Speaks streamed text a sentence at a time, so speech starts before the reply is complete
 * (and Chrome's habit of cutting off long utterances never bites). stop() is the barge-in.
 */
export class Speaker {
  private buffer = "";
  spoke = false;

  feed(delta: string) {
    this.buffer += delta;
    // Complete sentences: up to the last ., ! or ? followed by whitespace, or a newline.
    const m = this.buffer.match(/^([\s\S]*[.!?:](?=\s)|[\s\S]*\n)/);
    if (m) {
      this.buffer = this.buffer.slice(m[0].length);
      this.say(m[0]);
    }
  }

  flush() {
    const rest = this.buffer;
    this.buffer = "";
    this.say(rest);
  }

  say(text: string) {
    const clean = speakable(text);
    if (!clean || typeof window === "undefined" || !("speechSynthesis" in window)) return;
    this.spoke = true;
    window.speechSynthesis.speak(new SpeechSynthesisUtterance(clean));
  }

  stop() {
    this.buffer = "";
    if (typeof window !== "undefined" && "speechSynthesis" in window) window.speechSynthesis.cancel();
  }
}

export type ListenState = "idle" | "listening";

/**
 * Push-to-talk: start() listens until the speaker pauses (or stop() is called), showing interim
 * text, then hands the final transcript to onFinal. Starting always silences speech first.
 */
export function usePushToTalk(onFinal: (text: string) => void, onStart?: () => void) {
  const [state, setState] = useState<ListenState>("idle");
  const [interim, setInterim] = useState("");
  const [error, setError] = useState<string | null>(null);
  const rec = useRef<Recognition | null>(null);
  const finalText = useRef("");
  const handlers = useRef({ onFinal, onStart });

  useEffect(() => {
    handlers.current = { onFinal, onStart };
  });

  useEffect(() => () => rec.current?.abort(), []);

  const start = useCallback(() => {
    const Ctor = recognitionCtor();
    if (!Ctor || rec.current) return;
    handlers.current.onStart?.();
    setError(null);
    setInterim("");
    finalText.current = "";
    const r = new Ctor();
    r.lang = navigator.language || "en-US";
    r.interimResults = true;
    r.continuous = false;
    r.maxAlternatives = 1;
    r.onresult = (e) => {
      let live = "";
      for (let i = e.resultIndex; i < e.results.length; i++) {
        const res = e.results[i];
        if (res.isFinal) finalText.current += res[0].transcript;
        else live += res[0].transcript;
      }
      setInterim((finalText.current + live).trim());
    };
    r.onerror = (e) => {
      if (e.error === "no-speech" || e.error === "aborted") return;
      setError(e.error === "not-allowed" ? "Microphone access was blocked." : `Speech recognition failed (${e.error}).`);
    };
    r.onend = () => {
      rec.current = null;
      setState("idle");
      setInterim("");
      const text = finalText.current.trim();
      if (text) handlers.current.onFinal(text);
    };
    rec.current = r;
    setState("listening");
    r.start();
  }, []);

  const stop = useCallback(() => rec.current?.stop(), []);

  return { state, interim, error, start, stop };
}
