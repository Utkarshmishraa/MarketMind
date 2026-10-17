"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import type { Analytics, DataQuality, Explanation, MarketStatus, TradeStats } from "@/lib/types";
import { errorMessage, readEvents } from "@/lib/stream";
import { AiChip } from "@/lib/ai";
import { Badge, getJSON } from "@/lib/ui";
import { istStamp } from "@/lib/time";

const QUALITY_TONE = {
  LIVE_FRESH: "ok", DEGRADED: "warn", STALE: "warn", CONFLICT: "bad", NON_LIVE: "bad", UNKNOWN: "muted",
} as const;

function pct(v: number | null | undefined): string {
  return v == null ? "n/a" : `${(v * 100).toFixed(1)}%`;
}
function num(v: number | null | undefined, digits = 2): string {
  return v == null ? "n/a" : v.toFixed(digits);
}

function QualityBadge({ q }: { q: DataQuality }) {
  return (
    <span title={q.reasons.join("; ") || "Live, fresh and agreeing"}>
      <Badge tone={QUALITY_TONE[q.level]}>{q.level.replace("_", " ")}</Badge>
    </span>
  );
}

function Stat({ label, value, sub }: { label: string; value: string; sub?: string }) {
  return (
    <div className="stat">
      <div className="stat-label">{label}</div>
      <div className="stat-value">{value}</div>
      {sub && <div className="stat-sub">{sub}</div>}
    </div>
  );
}

function StatsGrid({ s }: { s: TradeStats }) {
  const ci = s.win_rate_ci95 ? `95% range ${pct(s.win_rate_ci95[0])} to ${pct(s.win_rate_ci95[1])}` : undefined;
  return (
    <div className="stats">
      <Stat label="Closed trades" value={String(s.n_closed)} sub={`${s.wins} won, ${s.losses} lost`} />
      <Stat label="Win rate" value={pct(s.win_rate)} sub={ci} />
      <Stat label="Expectancy" value={`${num(s.expectancy_points)} pts`} sub="average per trade" />
      <Stat label="Profit factor" value={num(s.profit_factor)} sub={s.profit_factor == null ? "no losing trades" : "won / lost"} />
      <Stat label="Max drawdown" value={`${num(s.max_drawdown_points)} pts`} sub={`longest losing streak ${s.longest_losing_streak}`} />
      <Stat label="Total" value={`${num(s.total_points)} pts`} sub={s.avg_r != null ? `avg ${num(s.avg_r)} R over ${s.r_trades}` : undefined} />
    </div>
  );
}

export default function Market() {
  const [status, setStatus] = useState<MarketStatus | null>(null);
  const [statusErr, setStatusErr] = useState<string | null>(null);
  const [analytics, setAnalytics] = useState<Analytics | null>(null);
  const [analyticsErr, setAnalyticsErr] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [stage, setStage] = useState<string | null>(null);
  const [explanation, setExplanation] = useState<Explanation | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [stopped, setStopped] = useState(false);
  const abort = useRef<AbortController | null>(null);

  const loadStatus = useCallback(async () => {
    try {
      setStatus(await getJSON<MarketStatus>("/api/aiad/market/status"));
      setStatusErr(null);
    } catch (e) {
      setStatusErr(e instanceof Error ? e.message : "request failed");
    }
  }, []);

  const loadAnalytics = useCallback(async () => {
    try {
      setAnalytics(await getJSON<Analytics>("/api/aiad/market/analytics"));
      setAnalyticsErr(null);
    } catch (e) {
      setAnalytics(null);
      setAnalyticsErr(e instanceof Error ? e.message : "request failed");
    }
  }, []);

  useEffect(() => {
    void loadStatus();
    void loadAnalytics();
  }, [loadStatus, loadAnalytics]);

  async function explain() {
    if (running) return;
    setRunning(true);
    setExplanation(null);
    setError(null);
    setStopped(false);
    setStage("fetching");
    const controller = new AbortController();
    abort.current = controller;
    try {
      const res = await fetch("/api/aiad/market/explain", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({}),
        signal: controller.signal,
      });
      if (!res.ok) throw new Error(await errorMessage(res));
      for await (const ev of readEvents(res)) {
        if (ev.type === "stage") setStage(String(ev.stage));
        else if (ev.type === "result") setExplanation(ev as unknown as Explanation);
        else if (ev.type === "error") setError(String(ev.message ?? "The request failed."));
      }
    } catch (x) {
      if (x instanceof DOMException && x.name === "AbortError") setStopped(true);
      else setError(x instanceof Error ? x.message : "The request failed.");
    } finally {
      setRunning(false);
      setStage(null);
      abort.current = null;
    }
  }

  const d = status?.decision ?? null;

  return (
    <div className="stack-lg">
      <section className="card" aria-labelledby="mia-h">
        <div className="chat-head">
          <h2 id="mia-h">Market Inteli Assist</h2>
          <button className="ghost" onClick={() => void loadStatus()}>
            Refresh
          </button>
        </div>
        <p className="muted small">
          AIAD reads MIA&apos;s decisions and paper trades (read-only, validated here) and does all the AI work itself. MIA
          decides; nothing here places or suggests a trade.
        </p>
        {statusErr && <div className="notice bad">{statusErr}</div>}
        {status && (
          <div className="row small">
            <Badge tone={status.reachable ? "ok" : "bad"}>{status.reachable ? "MIA reachable" : "MIA not reachable"}</Badge>
            <span className="muted">{status.mia_url}</span>
            {!status.reachable && <span>{status.detail}</span>}
          </div>
        )}
        {status && !status.reachable && (
          <div className="notice warn">
            Start MIA, or point AIAD at it with the <code>AIAD_MIA_URL</code> environment variable (default
            http://127.0.0.1:8001; only this machine or a private network is allowed).
          </div>
        )}
        {status?.decision_error && <div className="notice warn">{status.decision_error}</div>}

        {d && (
          <div className="decision-card">
            <div className="row">
              <strong className="token">{d.decision}</strong>
              <Badge tone="info">{d.instrument}</Badge>
              {d.mode && <Badge tone="muted">{d.mode}</Badge>}
              <QualityBadge q={d.data_quality} />
              <time className="muted small" dateTime={d.created_at ?? undefined}>{istStamp(d.created_at) || "time unavailable"}</time>
            </div>
            <dl>
              <dt>Setup</dt>
              <dd>{d.setup_state ?? "none"}</dd>
              <dt>Regime</dt>
              <dd>{d.regime ?? "unknown"}</dd>
              <dt>Risk gate</dt>
              <dd>{d.risk_status ?? "unknown"}</dd>
              <dt>MIA data confidence</dt>
              <dd>{d.data_confidence ?? "unknown"}</dd>
            </dl>
            {d.data_quality.level !== "LIVE_FRESH" && (
              <div className="notice warn small">
                AIAD judges this data as <strong>{d.data_quality.level.replace("_", " ")}</strong>:{" "}
                {d.data_quality.reasons.slice(0, 3).join("; ")}
              </div>
            )}
            <ul className="reasons small">
              {d.reasons.map((r) => (
                <li key={r}>{r}</li>
              ))}
            </ul>
            <div className="row">
              {running ? (
                <button className="stop" onClick={() => abort.current?.abort()}>
                  Stop
                </button>
              ) : (
                <button onClick={() => void explain()}>Explain with local AI</button>
              )}
              {running && (
                <span className="progress" role="status">
                  <span className="spinner" aria-hidden="true" />
                  {stage === "fetching" ? "Reading the decision from MIA…" : "The local model is analyzing…"}
                </span>
              )}
            </div>
          </div>
        )}

        {stopped && <div className="notice warn">Stopped. The current model attempt finishes first.</div>}
        {error && <div className="notice bad">{error}</div>}

        {explanation && (
          <div className="result" aria-live="polite">
            <div className="result-head">
              <Badge tone={explanation.status === "ok" ? "ok" : "bad"}>
                {explanation.status === "ok" ? "validated" : explanation.status}
              </Badge>
              <QualityBadge q={explanation.data_quality} />
              {explanation.result && <AiChip />}
              <span className="muted small">
                {explanation.usage.attempts} attempt(s), {explanation.usage.completion_tokens} tokens, {explanation.usage.seconds}s
              </span>
            </div>
            {explanation.warnings.map((w) => (
              <div key={w} className="notice warn small">
                {w}
              </div>
            ))}
            {explanation.result && (
              <>
                <p>{explanation.result.summary}</p>
                <h3 className="h3">What the evidence shows</h3>
                <ul className="drivers">
                  {explanation.result.drivers.map((dr) => (
                    <li key={dr.statement}>
                      {dr.statement}
                      <div className="chips">
                        {dr.evidence.map((e) => (
                          <code key={e} className="chip">
                            {e}
                          </code>
                        ))}
                      </div>
                    </li>
                  ))}
                </ul>
                {(["contradictions", "risk_flags", "missing_information"] as const).map(
                  (k) =>
                    explanation.result![k].length > 0 && (
                      <div key={k}>
                        <h3 className="h3">{k.replace("_", " ")}</h3>
                        <ul className="small">
                          {explanation.result![k].map((x) => (
                            <li key={x}>{x}</li>
                          ))}
                        </ul>
                      </div>
                    ),
                )}
                {explanation.result.uncertainty && <p className="muted small">Uncertainty: {explanation.result.uncertainty}</p>}
              </>
            )}
            <h3 className="h3">Validation</h3>
            <ul className="checks small">
              {explanation.validation.checks.map((c) => (
                <li key={c.name} className={c.passed ? "pass" : "fail"}>
                  <span aria-label={c.passed ? "passed" : "failed"}>{c.passed ? "✓" : "✗"}</span> {c.name.replace(/_/g, " ")}
                  {c.detail && <span className="muted"> ({c.detail})</span>}
                </li>
              ))}
            </ul>
            <p className="muted small">{explanation.disclaimer}</p>
          </div>
        )}
      </section>

      <section className="card" aria-labelledby="an-h">
        <div className="chat-head">
          <h2 id="an-h">Trade analytics</h2>
          <button className="ghost" onClick={() => void loadAnalytics()}>
            Refresh
          </button>
        </div>
        <p className="muted small">
          Computed by code from MIA&apos;s paper trades, never by a model. Every figure has its sample size, and small samples are
          labelled instead of presented as findings.
        </p>
        {analyticsErr && <div className="notice warn">{analyticsErr}</div>}
        {analytics && (
          <>
            <div className="row small">
              <Badge tone={analytics.overall.reliability.label === "reasonable" ? "ok" : "warn"}>
                sample: {analytics.overall.reliability.label}
              </Badge>
              <span className="muted">{analytics.overall.reliability.note}</span>
              <span className="muted">
                {analytics.records_pulled} trades read, {analytics.records_unreadable} unreadable
              </span>
            </div>
            {analytics.overall.n_closed === 0 ? (
              <p className="muted">No closed trades with an outcome yet.</p>
            ) : (
              <StatsGrid s={analytics.overall} />
            )}
            {analytics.warnings.map((w) => (
              <div key={w} className="notice warn small">
                {w}
              </div>
            ))}
            {Object.entries(analytics.breakdowns).map(([dim, groups]) => (
              <div key={dim} className="scroll">
                <h3 className="h3">By {dim.replace("_", " ")}</h3>
                <table>
                  <thead>
                    <tr>
                      <th>{dim.replace("_", " ")}</th>
                      <th>Trades</th>
                      <th>Win rate</th>
                      <th>Expectancy</th>
                      <th>Total</th>
                      <th>Reading</th>
                    </tr>
                  </thead>
                  <tbody>
                    {groups.map((g) => (
                      <tr key={g.key} className={g.insufficient_sample ? "dim" : ""}>
                        <td>{g.key}</td>
                        <td>{g.stats.n_closed}</td>
                        <td>{pct(g.stats.win_rate)}</td>
                        <td>{num(g.stats.expectancy_points)} pts</td>
                        <td>{num(g.stats.total_points)} pts</td>
                        <td className="small">
                          {g.insufficient_sample ? <Badge tone="muted">too few trades to say anything</Badge> : g.stats.reliability.label}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
            <p className="muted small">{analytics.note}</p>
          </>
        )}
      </section>
    </div>
  );
}
