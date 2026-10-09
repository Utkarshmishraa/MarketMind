"use client";

import { useEffect, useRef, useState } from "react";
import type { ModelInfo } from "@/lib/types";
import { errorMessage, readEvents } from "@/lib/stream";
import { AiChip } from "@/lib/ai";

interface Turn {
  role: "user" | "assistant";
  content: string;
  meta?: string;
  error?: string;
  stopped?: boolean;
  note?: string;
}

const SUGGESTIONS = [
  "Explain what a race condition is, with a tiny Python example.",
  "Write a regex that matches an ISO date like 2026-10-03.",
  "What are the trade-offs between SQLite and PostgreSQL for a local app?",
];

export default function Chat() {
  const [turns, setTurns] = useState<Turn[]>([]);
  const [input, setInput] = useState("");
  const [sending, setSending] = useState(false);
  const [routeInfo, setRouteInfo] = useState<string | null>(null);
  const [models, setModels] = useState<ModelInfo[]>([]);
  const [model, setModel] = useState<string>("auto");
  // One polite announcement per reply (complete, stopped or failed); the conversation itself is not a live region, so a
  // screen reader is not made to read every streamed token.
  const [announcement, setAnnouncement] = useState("");
  const abort = useRef<AbortController | null>(null);
  const bottom = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    void (async () => {
      try {
        const res = await fetch("/api/aiad/models", { cache: "no-store" });
        if (!res.ok) return;
        const all = ((await res.json()) as { models: ModelInfo[] }).models;
        // Only verified-local models that can chat (embedding models are excluded).
        const chatty = all.filter((m) => m.local_verified && m.declared_capabilities.includes("text"));
        setModels(chatty);
        let saved: string | null = null;
        try {
          saved = window.localStorage.getItem("aiad-chat-model");
        } catch {
          /* storage unavailable */
        }
        const preferred = chatty.find((m) => m.id === saved) ?? chatty.find((m) => m.id.startsWith("qwen3:8b"));
        setModel(saved === "auto" ? "auto" : (preferred?.id ?? "auto"));
      } catch {
        /* the selector simply stays on Auto */
      }
    })();
  }, []);

  function chooseModel(next: string) {
    setModel(next);
    try {
      window.localStorage.setItem("aiad-chat-model", next);
    } catch {
      /* ignore */
    }
  }

  useEffect(() => {
    bottom.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [turns]);

  function stop() {
    abort.current?.abort();
  }

  // Esc ends a running stream (the composer is disabled while streaming, so listen on the window).
  useEffect(() => {
    if (!sending) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") stop();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [sending]);

  function patchLast(update: (t: Turn) => Turn) {
    setTurns((prev) => prev.map((t, i) => (i === prev.length - 1 ? update(t) : t)));
  }

  async function send(text: string) {
    const content = text.trim();
    if (!content || sending) return;
    const history = [...turns.filter((t) => !t.error), { role: "user" as const, content }];
    setTurns([...turns, { role: "user", content }, { role: "assistant", content: "" }]);
    setInput("");
    setSending(true);
    setRouteInfo(null);
    setAnnouncement("");
    let outcome = "Reply complete.";
    const controller = new AbortController();
    abort.current = controller;
    try {
      const res = await fetch("/api/aiad/chat", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({
          messages: history.map(({ role, content }) => ({ role, content })),
          ...(model !== "auto" ? { model } : {}),
        }),
        signal: controller.signal,
      });
      if (!res.ok) {
        patchLast((t) => ({ ...t, error: "" }));
        throw new Error(await errorMessage(res));
      }
      for await (const ev of readEvents(res)) {
        if (ev.type === "route") {
          setRouteInfo(`${ev.model} · ${ev.strategy}${Number(ev.dropped) > 0 ? ` · ${ev.dropped} older message(s) trimmed to fit` : ""}`);
        } else if (ev.type === "status") {
          patchLast((t) => ({ ...t, note: String(ev.message ?? "") }));
        } else if (ev.type === "token") {
          patchLast((t) => ({ ...t, note: undefined, content: t.content + String(ev.text) }));
        } else if (ev.type === "done") {
          const bits = [
            ev.model,
            ev.tokens_per_second ? `${ev.tokens_per_second} tok/s` : null,
            ev.completion_tokens ? `${ev.completion_tokens} tokens` : null,
            ev.seconds ? `${ev.seconds}s` : null,
            ev.truncated ? "cut off at the length limit" : null,
          ].filter(Boolean);
          patchLast((t) => ({ ...t, meta: bits.join(" · ") }));
        } else if (ev.type === "error") {
          patchLast((t) => ({ ...t, error: String(ev.message ?? "The request failed.") }));
          outcome = "The reply failed.";
        }
      }
    } catch (e) {
      if (e instanceof DOMException && e.name === "AbortError") {
        patchLast((t) => ({ ...t, stopped: true }));
        outcome = "Reply stopped.";
      } else {
        patchLast((t) => ({ ...t, error: e instanceof Error ? e.message : "The request failed." }));
        outcome = "The reply failed.";
      }
    } finally {
      setSending(false);
      abort.current = null;
      setAnnouncement(outcome);
    }
  }

  return (
    <section className="card chat" aria-labelledby="chat-h">
      <div className="chat-head">
        <h2 id="chat-h">Chat with your local model</h2>
        <div className="chat-actions">
          <label className="model-pick">
            <span className="muted small">Model</span>
            <select value={model} onChange={(e) => chooseModel(e.target.value)} disabled={sending} aria-label="Chat model">
              <option value="auto">Auto (router decides)</option>
              {models.map((m) => (
                <option key={m.id} value={m.id}>
                  {m.id}
                  {m.resident ? " (loaded)" : ""}
                </option>
              ))}
            </select>
          </label>
          {routeInfo && <span className="badge info">{routeInfo}</span>}
          <button className="ghost" onClick={() => setTurns([])} disabled={sending || turns.length === 0}>
            New chat
          </button>
        </div>
      </div>
      <p className="muted small">
        Runs on this machine. The router picks the model and checks that your hardware can run it safely. Nothing is sent to a
        cloud provider, and your messages are not stored.
      </p>

      <div className="messages" role="region" aria-label="Conversation">
        {turns.length === 0 && (
          <div className="empty">
            <p>Ask anything. For example:</p>
            <div className="suggestions">
              {SUGGESTIONS.map((s) => (
                <button key={s} className="ghost" onClick={() => void send(s)}>
                  {s}
                </button>
              ))}
            </div>
          </div>
        )}
        {turns.map((t, i) => (
          <div key={i} className={`bubble ${t.role}`} aria-busy={sending && t.role === "assistant" && i === turns.length - 1}>
            <div className="who">{t.role === "user" ? "You" : <>Local model {t.content && <AiChip />}</>}</div>
            <div className="text">
              {t.content || (t.role === "assistant" && !t.error && !t.stopped ? <span className="dots" aria-label="thinking" /> : null)}
              {t.stopped && <em className="muted"> (stopped)</em>}
            </div>
            {t.note && !t.content && <div className="meta">{t.note}</div>}
            {t.error && <div className="notice bad">{t.error}</div>}
            {t.meta && <div className="meta">{t.meta}</div>}
          </div>
        ))}
        <div ref={bottom} />
      </div>
      <div className="sr-only" role="status" aria-live="polite">
        {announcement}
      </div>

      <form
        className="composer"
        onSubmit={(e) => {
          e.preventDefault();
          void send(input);
        }}
      >
        <textarea
          value={input}
          onChange={(e) => setInput(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter" && !e.shiftKey) {
              e.preventDefault();
              void send(input);
            }
          }}
          placeholder="Message the local model (Enter to send, Shift+Enter for a new line)"
          rows={2}
          maxLength={8000}
          aria-label="Message"
          disabled={sending}
        />
        {sending ? (
          <button type="button" className="stop" onClick={stop} title="Stop (Esc)">
            Stop
          </button>
        ) : (
          <button type="submit" disabled={!input.trim()}>
            Send
          </button>
        )}
      </form>
    </section>
  );
}
