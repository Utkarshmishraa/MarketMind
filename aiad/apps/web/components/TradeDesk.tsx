"use client";

// Trade desk (T-178): ask the local model about the trades, ideas and decisions that land in MIA's Orchestrator.
// Answers come only from MIA's own evidence, are checked (no trade instructions, every figure must be in the
// evidence) and are advisory: MIA decides, nothing here places or suggests a trade.

import { useCallback, useEffect, useRef, useState } from "react";
import { errorMessage, readEvents } from "@/lib/stream";
import { AiChip } from "@/lib/ai";
import { Badge, getJSON } from "@/lib/ui";

interface DeskIdea {
  idea_id: string; symbol: string; kind?: string; family?: string; horizon?: string; side?: string; status?: string;
  entry_at?: string; entry?: number; stop?: number; targets?: number[]; score?: number; notify?: boolean;
  levels?: DeskLevels;
}
/** Rehearsal 9 Oct: AIAD's desk_levels: no levels shows "—" (never 0); the stop is the one at entry; flags in words. */
interface DeskLevels {
  state: "OK" | "NO_LEVELS" | "INCONSISTENT"; entry: number | null; stop_at_entry: number | null;
  current_stop: number | null; trailed: boolean; note: string | null;
}
interface DeskDecision {
  decision_id: string; time?: string; instrument?: string; decision?: string; direction?: string; blocks: string[];
}
interface Desk {
  session: string; mode: string; ideas: DeskIdea[]; decisions: DeskDecision[];
  no_trade_summary: { count: number; most_common_blocks: Record<string, number> };
  block_meanings: Record<string, string>;
}
interface Check { name: string; passed: boolean; detail?: string | null }
/** Set when the output guard withheld every answer: plain reason, what was found, whose answer, the attempt path. */
interface Withheld { reason: string; rule?: string; phrase?: string; provider?: string | null; attempts?: string[] }
interface Answer {
  status: string; result?: { text?: string } | null; warnings: string[];
  model_path: { model_id: string; location?: string; outcome: string; failure_type?: string | null }[];
  withheld?: Withheld | null;
  usage: { attempts: number; seconds: number; completion_tokens: number };
  validation: { passed: boolean; checks: Check[] }; disclaimer?: string; evidence_used?: unknown;
}
type Focus = { kind: "idea" | "decision"; id: string; label: string } | null;
/** 8 Oct 2026: AIAD's one test-mode state (GET /v1/market/test-mode, from MIA). Closed = live data only. */
interface TestGate { available: boolean; reason: string; label: string; market_live?: boolean | null }
const TEST_CLOSED: TestGate = { available: false, reason: "TEST data is off until MIA reports the market session.", label: "TEST / HISTORICAL REPLAY" };

const SUGGESTED = [
  "Summarise today's session: which ideas opened, how they progressed and why most decisions were NO_TRADE.",
  "Which risk blocks stopped NIFTY setups today, in plain words?",
  "Which ideas hit their stop or target, and when?",
];

function time(iso?: string): string {
  if (!iso) return "";
  const d = new Date(iso.replace(" ", "T"));
  return Number.isNaN(d.getTime()) ? iso : d.toLocaleTimeString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", hour12: false });
}

const DASH = "—";
/** A level cell: a positive price, else a dash (a stored 0 is "no level", never a price). */
export function levelText(v?: number | null): string {
  return typeof v === "number" && Number.isFinite(v) && v > 0 ? String(v) : DASH;
}
/** Kind · horizon without repeating a word ("OPTION · OPTION" read as a typo). */
export function kindText(kind?: string, horizon?: string): string {
  return [...new Set([kind, horizon].filter(Boolean))].join(" · ");
}
/** Entry / stop cells and the note under them, from AIAD's levels (older AIAD: the raw fields, zeros as a dash). */
export function levelCells(i: DeskIdea): { entry: string; stop: string; note: string | null; bad: boolean } {
  const lv = i.levels;
  if (!lv) return { entry: levelText(i.entry), stop: levelText(i.stop), note: null, bad: false };
  if (lv.state === "NO_LEVELS") return { entry: DASH, stop: DASH, note: lv.note ? `no levels: ${lv.note}` : "no levels", bad: false };
  if (lv.state === "INCONSISTENT") return { entry: levelText(lv.entry), stop: levelText(lv.stop_at_entry), note: lv.note || "levels inconsistent", bad: true };
  return { entry: levelText(lv.entry), stop: levelText(lv.stop_at_entry), note: lv.trailed ? `trailed to ${levelText(lv.current_stop)}` : null, bad: false };
}

export default function TradeDesk() {
  const [desk, setDesk] = useState<Desk | null>(null);
  const [deskErr, setDeskErr] = useState<string | null>(null);
  const [session, setSession] = useState("");
  const [mode, setMode] = useState<"live" | "replay">("live");
  const [testGate, setTestGate] = useState<TestGate>(TEST_CLOSED);
  const [question, setQuestion] = useState("");
  const [focus, setFocus] = useState<Focus>(null);
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [info, setInfo] = useState<string | null>(null);
  const [answer, setAnswer] = useState<Answer | null>(null);
  const [error, setError] = useState<string | null>(null);
  const abort = useRef<AbortController | null>(null);

  const load = useCallback(async () => {
    try {
      const q = new URLSearchParams({ mode, ...(session ? { session } : {}) });
      setDesk(await getJSON<Desk>(`/api/aiad/market/desk?${q}`));
      setDeskErr(null);
    } catch (e) {
      setDeskErr(e instanceof Error ? e.message : "MIA could not be read");
    }
  }, [mode, session]);

  useEffect(() => {
    void load();
    const id = setInterval(() => { if (!document.hidden) void load(); }, 60000);   // trades land during the session
    return () => clearInterval(id);
  }, [load]);

  useEffect(() => {   // 8 Oct: Replay (TEST) only outside market hours; during the session it is switched off and disabled
    const check = async () => {
      try { setTestGate(await getJSON<TestGate>("/api/aiad/market/test-mode")); } catch { setTestGate(TEST_CLOSED); }
    };
    void check();
    const id = setInterval(() => { void check(); }, 60000);
    return () => clearInterval(id);
  }, []);
  useEffect(() => { if (!testGate.available && mode === "replay") setMode("live"); }, [testGate, mode]);

  useEffect(() => {   // deep link from MIA: ?tab=market&idea=<id> or &decision=<id>
    const p = new URLSearchParams(window.location.search);
    if (p.get("mode") === "replay") setMode("replay");
    const idea = p.get("idea");
    const decision = p.get("decision");
    if (idea) {
      setFocus({ kind: "idea", id: idea, label: `idea ${idea}` });
      setQuestion("Explain this idea: why it was opened, what happened to it since, and what the evidence shows.");
    } else if (decision) {
      setFocus({ kind: "decision", id: decision, label: `decision ${decision.slice(0, 8)}` });
      setQuestion("Explain this decision and every reason that blocked or allowed it, in plain words.");
    }
  }, []);

  async function ask(text?: string) {
    const q = (text ?? question).trim();
    if (running || q.length < 3) return;
    setQuestion(q);
    setRunning(true);
    setAnswer(null);
    setError(null);
    setInfo(null);
    setStage("fetching");
    const controller = new AbortController();
    abort.current = controller;
    try {
      const body: Record<string, string> = { question: q, mode };
      if (session) body.session = session;
      if (focus?.kind === "idea") body.idea_id = focus.id;
      if (focus?.kind === "decision") body.decision_id = focus.id;
      const res = await fetch("/api/aiad/market/ask", {
        method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body), signal: controller.signal,
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      for await (const ev of readEvents(res)) {
        if (ev.type === "stage") setStage(String(ev.stage));
        else if (ev.type === "evidence") setInfo(`Session ${ev.session}: ${ev.ideas} ideas, ${ev.decisions} non-NO_TRADE decisions, ${ev.no_trade} NO_TRADE${ev.focus ? ", plus the selected item in full" : ""}.`);
        else if (ev.type === "result") setAnswer(ev as unknown as Answer);
        else if (ev.type === "error") setError(String(ev.message ?? "The request failed."));
      }
    } catch (x) {
      if (!(x instanceof DOMException && x.name === "AbortError")) setError(x instanceof Error ? x.message : "The request failed.");
    } finally {
      setRunning(false);
      setStage(null);
      abort.current = null;
    }
  }

  const blocks = Object.entries(desk?.no_trade_summary.most_common_blocks ?? {});

  return (
    <section className="card" aria-labelledby="desk-h">
      <div className="chat-head">
        <h2 id="desk-h">Trade desk</h2>
        <div className="row small">
          <select value={mode} onChange={(e) => setMode(e.target.value as "live" | "replay")} title="Live session ideas, or ideas from historical replay (labelled TEST)">
            <option value="live">Live</option>
            <option value="replay" disabled={!testGate.available} title={testGate.available ? "TEST / historical replay data, never live" : testGate.reason}>
              {testGate.available ? "Replay (TEST)" : "Replay (TEST) — off during market hours"}
            </option>
          </select>
          <input type="date" value={session} onChange={(e) => setSession(e.target.value)} title="Session date; empty = today (or the latest session on a holiday)" />
          <button className="ghost" onClick={() => void load()}>Refresh</button>
        </div>
      </div>
      <p className="muted small">
        Ask about any trade idea or decision that lands in MIA&apos;s Orchestrator. The local model answers only from MIA&apos;s own
        evidence; every answer is checked (no trade instructions, every figure must be in the evidence). Advisory only — MIA decides
        and nothing here places or suggests a trade. Refreshes every minute.
      </p>
      {mode === "replay" && (
        <div className="notice warn" role="status"><strong>TEST DATA</strong> · {testGate.label}: ideas replayed from historical sessions, not live. Switch to Live to return.</div>
      )}
      {mode === "live" && !testGate.available && testGate.market_live && (
        <p className="muted small" title={testGate.reason}>Live data only: Replay (TEST) is off while the market is live.</p>
      )}
      {deskErr && <div className="notice warn">{deskErr}</div>}

      {desk && (
        <>
          <div className="row small">
            <Badge tone="info">{desk.session}</Badge>
            <span className="muted">{desk.ideas.length} ideas · {desk.decisions.length} non-NO_TRADE decisions · {desk.no_trade_summary.count} NO_TRADE</span>
            {focus && (
              <span>
                <Badge tone="ok">asking about {focus.label}</Badge>{" "}
                <button className="ghost" onClick={() => setFocus(null)} title="Ask about the whole session instead">clear</button>
              </span>
            )}
          </div>
          {desk.ideas.length > 0 && (
            <div className="scroll">
              <table>
                <thead><tr><th>Time</th><th>Symbol</th><th>Kind</th><th>Side</th><th>Status</th><th>Entry</th><th title="The stop in force at entry; a stop moved after a target is shown under it">Stop at entry</th><th>Targets</th><th></th></tr></thead>
                <tbody>
                  {desk.ideas.map((i) => { const lv = levelCells(i); return (
                    <tr key={i.idea_id}>
                      <td>{time(i.entry_at)}</td><td>{i.symbol}</td><td>{kindText(i.kind, i.horizon)}</td>
                      <td>{i.side}</td><td>{i.status}</td><td>{lv.entry}</td>
                      <td>{lv.bad ? <Badge tone="warn">{lv.stop}</Badge> : lv.stop}{lv.note ? <div className={lv.bad ? "small" : "small muted"}>{lv.note}</div> : null}</td>
                      <td>{(i.targets ?? []).filter((t) => t > 0).join(" / ") || DASH}</td>
                      <td><button className="ghost" title="Ask the local model about this idea (advisory)"
                        onClick={() => { setFocus({ kind: "idea", id: i.idea_id, label: `${i.symbol} ${i.side ?? ""} idea` }); void ask("Explain this idea: why it was opened, what happened to it since, and what the evidence shows."); }}>Ask</button></td>
                    </tr>
                  ); })}
                </tbody>
              </table>
            </div>
          )}
          {desk.decisions.length > 0 && (
            <div className="scroll">
              <h3 className="h3">Decisions other than NO_TRADE</h3>
              <table>
                <thead><tr><th>Time</th><th>Instrument</th><th>Decision</th><th>Direction</th><th>Blocks</th><th></th></tr></thead>
                <tbody>
                  {desk.decisions.map((d) => (
                    <tr key={d.decision_id}>
                      <td>{time(d.time)}</td><td>{d.instrument}</td><td>{d.decision}</td><td>{d.direction}</td>
                      <td className="small">{d.blocks.slice(0, 3).join(", ")}</td>
                      <td><button className="ghost" title="Ask the local model about this decision (advisory)"
                        onClick={() => { setFocus({ kind: "decision", id: d.decision_id, label: `${d.decision} at ${time(d.time)}` }); void ask("Explain this decision and every reason that blocked or allowed it, in plain words."); }}>Ask</button></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
          {blocks.length > 0 && (
            <details className="small">
              <summary>Why decisions were NO_TRADE ({desk.no_trade_summary.count})</summary>
              <ul>{blocks.map(([code, n]) => <li key={code}><code>{code}</code> × {n} — {desk.block_meanings[code] ?? ""}</li>)}</ul>
            </details>
          )}
        </>
      )}

      <div className="stack">
        <textarea rows={2} value={question} maxLength={500} placeholder="Ask about today's trades, an idea, a decision or a risk block…"
          onChange={(e) => setQuestion(e.target.value)} onKeyDown={(e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) void ask(); }} />
        <div className="row small">
          {running ? (
            <button className="stop" onClick={() => abort.current?.abort()}>Stop</button>
          ) : (
            <button onClick={() => void ask()} disabled={question.trim().length < 3} title="Answered by the local model from MIA's evidence (advisory)">Ask</button>
          )}
          {SUGGESTED.map((s) => (
            <button key={s} className="ghost" disabled={running} onClick={() => void ask(s)}>{s.split(":")[0].split(",")[0]}</button>
          ))}
        </div>
        {running && (
          <span className="progress" role="status">
            <span className="spinner" aria-hidden="true" />
            {stage === "fetching" ? "Reading the evidence from MIA…" : "The local model is answering…"}
          </span>
        )}
        {info && <div className="muted small">{info}</div>}
        {error && <div className="notice bad">{error}</div>}
      </div>

      {answer && (
        <div className="result" aria-live="polite">
          <div className="result-head">
            <Badge tone={answer.status === "ok" ? "ok" : "bad"}>{answer.status === "ok" ? "checked" : answer.withheld ? "withheld" : answer.status}</Badge>
            {answer.result?.text && <AiChip />}
            <span className="muted small">{answer.usage.attempts} attempt(s) · {answer.usage.seconds}s</span>
          </div>
          {answer.withheld ? (
            <div className="notice bad" role="alert">
              <p>{answer.withheld.reason}</p>
              <p className="small">
                Provider: {answer.withheld.provider ?? "unknown"}
                {(answer.withheld.attempts ?? []).length > 0 && <> · attempts: {(answer.withheld.attempts ?? []).join(" → ")}</>}
              </p>
            </div>
          ) : null}
          {(answer.withheld ? answer.warnings.filter((w) => w !== answer.withheld?.reason) : answer.warnings).map((w) => (
            answer.withheld
              ? <div key={w} className="muted small">Technical detail: {w}</div>
              : <div key={w} className="notice warn small">{w}</div>
          ))}
          {answer.result?.text && <p style={{ whiteSpace: "pre-wrap" }}>{answer.result.text}</p>}
          <ul className="checks small">
            {answer.validation.checks.map((c) => (
              <li key={c.name} className={c.passed ? "pass" : "fail"}>
                <span aria-label={c.passed ? "passed" : "failed"}>{c.passed ? "✓" : "✗"}</span> {c.name.replace(/_/g, " ")}
                {c.detail && <span className="muted"> ({c.detail})</span>}
              </li>
            ))}
          </ul>
          <details className="small">
            <summary>Evidence the model was given</summary>
            <pre className="code">{JSON.stringify(answer.evidence_used, null, 2)}</pre>
          </details>
          {answer.disclaimer && <p className="muted small">{answer.disclaimer}</p>}
        </div>
      )}
    </section>
  );
}
