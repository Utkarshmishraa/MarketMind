"use client";

import { useCallback, useEffect, useState } from "react";
import { AiChip } from "@/lib/ai";
import { Badge, getJSON } from "@/lib/ui";

interface Step { model_id: string; location?: string; outcome: string; failure_type?: string | null }
interface Row {
  id: number;
  created_at: string;
  finished_at: string | null;
  client: string;
  capability: string;
  priority: string;
  status: string;
  model: string | null;
  location: string | null;
  seconds: number | null;
  model_path: Step[] | null;
  warnings: string[];
  compacted?: boolean;
  context?: unknown;
  result?: unknown;
}

interface Facets { clients: Record<string, number>; statuses: Record<string, number>; kinds: Record<string, number> }
interface Retention { value: number; source: string; env_default: number }
const KIND_LABEL: Record<string, string> = { intelligence: "Intelligence (market)", text: "Text", knowledge: "Knowledge" };

const STATUS_TONE: Record<string, "ok" | "warn" | "bad" | "muted" | "info"> = {
  ok: "ok", unavailable: "warn", rejected: "bad", error: "bad", running: "info",
};

function time(iso: string | null): string {
  return iso ? new Date(iso).toLocaleString("en-IN", { timeZone: "Asia/Kolkata", hour: "2-digit", minute: "2-digit", second: "2-digit", day: "2-digit", month: "short" }) : "—";
}

/** Every request from MIA (and other clients): what was asked, which provider/model answered, how long it took, the evidence sent and the answer. */
export default function Requests() {
  const [rows, setRows] = useState<Row[] | null>(null);
  const [open, setOpen] = useState<Row | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [retention, setRetention] = useState<Retention | null>(null);
  const [kind, setKind] = useState("");
  const [status, setStatus] = useState("");
  const [client, setClient] = useState("");

  const load = useCallback(async () => {
    const q = new URLSearchParams({ limit: "100" });
    if (kind) q.set("kind", kind);
    if (status) q.set("status", status);
    if (client) q.set("client", client);
    try {
      const body = await getJSON<{ items: Row[]; facets?: Facets; retention?: Retention }>(`/api/aiad/data/requests?${q}`);
      setRows(body.items);
      setFacets(body.facets ?? null);
      setRetention(body.retention ?? null);
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : "requests unavailable");
    }
  }, [kind, status, client]);

  useEffect(() => {
    void load();
    const id = setInterval(() => void load(), 15000);
    return () => clearInterval(id);
  }, [load]);

  async function show(row: Row) {
    try {
      setOpen(await getJSON<Row>(`/api/aiad/data/requests/${row.id}`));
    } catch (e) {
      setError(e instanceof Error ? e.message : "request unavailable");
    }
  }

  return (
    <div className="stack-lg">
      <section className="card">
        <div className="chat-head">
          <h2>Requests</h2>
          <span className="muted">{rows ? `${rows.length} most recent · refreshes every 15 s` : "loading…"}</span>
        </div>
        <p className="muted">
          Each analysis a host application asked for: the capability, which provider and model answered (local Qwen or a
          cloud CLI where this machine allows it), how long it took, and — when opened — the exact evidence sent and the answer.
          Logged: market analyses, text generation, knowledge publish/search/purge from host applications, and analyses
          asked from this UI (client aiad-ui). Full evidence and answers are kept {retention ? `${retention.value} days` : "for the detail window"}
          {retention && retention.source === "ui" ? " (set on Overview)" : ""}; older requests are compacted to a summary
          (change it under Overview → Storage and retention).
        </p>
        <div className="form" style={{ gridTemplateColumns: "repeat(3, 1fr)" }}>
          <label>
            Kind
            <select value={kind} onChange={(e) => setKind(e.target.value)}>
              <option value="">All</option>
              {Object.keys(KIND_LABEL).map((k) => (
                <option key={k} value={k}>{KIND_LABEL[k]}{facets ? ` (${facets.kinds[k] ?? 0})` : ""}</option>
              ))}
            </select>
          </label>
          <label>
            Status
            <select value={status} onChange={(e) => setStatus(e.target.value)}>
              <option value="">All</option>
              {Object.entries(facets?.statuses ?? {}).map(([k, n]) => <option key={k} value={k}>{k} ({n})</option>)}
            </select>
          </label>
          <label>
            Client
            <select value={client} onChange={(e) => setClient(e.target.value)}>
              <option value="">All</option>
              {Object.entries(facets?.clients ?? {}).map(([k, n]) => <option key={k} value={k}>{k} ({n})</option>)}
            </select>
          </label>
        </div>
        {error && <p className="error">{error}</p>}
        {rows && rows.length === 0 && <p className="muted">No requests yet. They appear when MIA validates a signal or asks for text.</p>}
        {rows && rows.length > 0 && (
          <div className="table-wrap">
            <table>
              <thead>
                <tr><th>Time (IST)</th><th>Client</th><th>Capability</th><th>Priority</th><th>Status</th><th>Answered by</th><th>Seconds</th><th>Attempts</th><th></th></tr>
              </thead>
              <tbody>
                {rows.map((r) => (
                  <tr key={r.id}>
                    <td>{time(r.created_at)}</td>
                    <td>{r.client}</td>
                    <td>{r.capability}{r.compacted && <> <Badge tone="muted">summary only</Badge></>}</td>
                    <td>{r.priority}</td>
                    <td><Badge tone={STATUS_TONE[r.status] ?? "muted"}>{r.status}</Badge></td>
                    <td>{r.model ? `${r.model} (${r.location ?? "local"})` : "—"}</td>
                    <td>{r.seconds ?? "—"}</td>
                    <td title={(r.model_path ?? []).map((s) => `${s.model_id}: ${s.outcome}${s.failure_type ? ` (${s.failure_type})` : ""}`).join("\n")}>
                      {(r.model_path ?? []).length}
                    </td>
                    <td><button type="button" className="ghost" onClick={() => void show(r)}>Details</button></td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>

      {open && (
        <section className="card">
          <div className="chat-head">
            <h2>Request #{open.id} · {open.capability}</h2>
            <button type="button" className="ghost" onClick={() => setOpen(null)}>Close</button>
          </div>
          <p className="muted">
            {time(open.created_at)} → {time(open.finished_at)} · {open.client} · {open.status} · answered by {open.model ?? "nobody"}
            {open.seconds != null ? ` in ${open.seconds} s` : ""}
          </p>
          {(open.model_path ?? []).length > 0 && (
            <ol className="stack">
              {(open.model_path ?? []).map((s, i) => (
                <li key={i}>{s.model_id} ({s.location ?? "local"}): {s.outcome}{s.failure_type ? ` — ${s.failure_type}` : ""}</li>
              ))}
            </ol>
          )}
          {open.compacted && (
            <p className="notice warn small">This request is older than the detail window: its evidence and answer text were compacted; only the summary remains.</p>
          )}
          {(() => {
            const w = (open.result as { withheld?: { reason?: string; provider?: string | null; attempts?: string[] } } | null | undefined)?.withheld;
            return w?.reason ? (
              <p className="notice bad small">
                {w.reason}{w.provider ? ` (provider: ${w.provider})` : ""}
                {(w.attempts ?? []).length > 0 ? ` · attempts: ${(w.attempts ?? []).join(" → ")}` : ""}
              </p>
            ) : null;
          })()}
          <h3>Evidence sent</h3>
          <pre className="code">{JSON.stringify(open.context, null, 2)}</pre>
          <h3>Answer {(open.result as { status?: string } | null | undefined)?.status === "ok" && <AiChip />}</h3>
          <pre className="code">{JSON.stringify(open.result, null, 2)}</pre>
        </section>
      )}
    </div>
  );
}
