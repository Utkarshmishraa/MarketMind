"use client";

import { useCallback, useEffect, useState } from "react";
import { Badge, getJSON } from "@/lib/ui";

interface Citation { excerpt?: string; sourceName?: string; url?: string; publishedAt?: string; contentHash?: string }
interface Result {
  documentId: string;
  title?: string;
  symbol?: string;
  sourceType?: string;
  sourceName?: string;
  publishedAt?: string;
  url?: string;
  score?: number;
  citations?: Citation[];
}
interface Search { query: string; count: number; results: Result[]; retrieval?: { asOf?: string | null; corpusDocuments?: number } }
interface Metrics { documents?: { count?: number; chunks?: number; latestIndexedAt?: string | null; sourceTypes?: { sourceType?: string; count?: number }[] } }

const SOURCE_TYPES = ["", "market_news", "market_event", "ticker_snapshot", "orchestrator_decision", "orchestrator_daily_report", "orchestrator_review"];

/** Knowledge published by host applications (MIA: news, events, snapshots, research, Orchestrator evidence). */
export default function Knowledge({ initialSymbol = "" }: { initialSymbol?: string }) {
  const [metrics, setMetrics] = useState<Metrics | null>(null);
  const [q, setQ] = useState(initialSymbol ? `Reported news and research for ${initialSymbol}` : "");
  const [symbol, setSymbol] = useState(initialSymbol);
  const [sourceType, setSourceType] = useState("");
  const [asOf, setAsOf] = useState("");
  const [result, setResult] = useState<Search | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const loadMetrics = useCallback(async () => {
    try {
      setMetrics(await getJSON<Metrics>("/api/aiad/data/knowledge/metrics"));
    } catch (e) {
      setError(e instanceof Error ? e.message : "knowledge store unavailable");
    }
  }, []);

  const search = useCallback(async (query: string) => {
    if (!query.trim()) return;
    setBusy(true);
    setError(null);
    const params = new URLSearchParams({ q: query.trim(), limit: "10" });
    if (symbol.trim()) params.set("symbol", symbol.trim().toUpperCase());
    if (sourceType) params.set("source_type", sourceType);
    if (asOf) params.set("as_of", new Date(asOf).toISOString());
    try {
      setResult(await getJSON<Search>(`/api/aiad/data/knowledge/search?${params}`));
    } catch (e) {
      setResult(null);
      setError(e instanceof Error ? e.message : "search failed");
    } finally {
      setBusy(false);
    }
  }, [symbol, sourceType, asOf]);

  useEffect(() => {
    void loadMetrics();
    if (initialSymbol) void search(`Reported news and research for ${initialSymbol}`);
    // seeded once from the link
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  const docs = metrics?.documents;
  return (
    <div className="stack-lg">
      <section className="card">
        <div className="chat-head">
          <h2>Knowledge</h2>
          <span className="muted">
            {docs ? `${docs.count ?? 0} documents · ${docs.chunks ?? 0} chunks · last indexed ${docs.latestIndexedAt ?? "never"}` : "loading…"}
          </span>
        </div>
        <p className="muted">
          Evidence published by MIA (news, market events, ticker snapshots, research, Orchestrator decisions). Retrieval relevance is
          not factual confidence; check timestamps and original sources. Nothing here is a trading instruction.
        </p>
        <form
          className="stack"
          onSubmit={(e) => {
            e.preventDefault();
            void search(q);
          }}
        >
          <label>
            Question or keywords
            <input value={q} maxLength={300} onChange={(e) => setQ(e.target.value)} placeholder="e.g. banks credit growth" />
          </label>
          <div className="row">
            <label>
              Symbol
              <input value={symbol} maxLength={40} onChange={(e) => setSymbol(e.target.value)} placeholder="optional" />
            </label>
            <label>
              Source
              <select value={sourceType} onChange={(e) => setSourceType(e.target.value)}>
                {SOURCE_TYPES.map((t) => (
                  <option key={t} value={t}>{t || "any"}</option>
                ))}
              </select>
            </label>
            <label>
              As of (point in time)
              <input type="datetime-local" value={asOf} onChange={(e) => setAsOf(e.target.value)} />
            </label>
            <button type="submit" disabled={busy || !q.trim()}>{busy ? "Searching…" : "Search"}</button>
          </div>
        </form>
        {error && <p className="error">{error}</p>}
      </section>

      {result && (
        <section className="card">
          <div className="chat-head">
            <h2>{result.count} result{result.count === 1 ? "" : "s"}</h2>
            {result.retrieval?.asOf && <Badge tone="info">as of {result.retrieval.asOf}</Badge>}
          </div>
          {result.count === 0 && <p className="muted">No indexed evidence matches this question and time window.</p>}
          <ol className="stack">
            {result.results.map((r) => (
              <li key={r.documentId}>
                <div className="chat-head">
                  <strong>{r.title || r.documentId}</strong>
                  <span className="muted">
                    {[r.symbol, r.sourceType, r.sourceName, r.publishedAt].filter(Boolean).join(" · ")}
                  </span>
                </div>
                {(r.citations ?? []).slice(0, 2).map((c, i) => (
                  <p key={i}>
                    {c.excerpt}{" "}
                    <span className="muted">
                      {[c.sourceName, c.publishedAt].filter(Boolean).join(" · ")}
                      {c.url && (
                        <>
                          {" · "}
                          <a href={c.url} target="_blank" rel="noreferrer">source</a>
                        </>
                      )}
                    </span>
                  </p>
                ))}
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  );
}
