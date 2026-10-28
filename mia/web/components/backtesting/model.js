// T-1227: the Backtest page's mapper. It turns GET /api/orchestrator/backtest/families, GET
// /api/orchestrator/test-day/runs (T-1392), the saved daily-engine runs (/api/backtest/runs) and the user strategies' night
// runs into the words and formatted numbers the page shows. Formatting only: every figure, verdict and state arrives
// from the server; unknown stays "unknown" (never 0). Replay / research figures only; nothing here approves a trade.

import {backtestStatus} from '@/lib/ui-core/backtest-status.js';
import {plainCode} from '@/lib/ui-core/plain-words.js';

// ── nightly results per idea family (T-1021, T-1056, T-1063) ─────────────────────────────────────────────────────────
const FAMILY_NAMES = {
  STAGED_BREAKOUT: 'Staged breakout', STAGED_BREAKDOWN: 'Staged breakdown',
  INTRADAY_BREAKOUT: 'Intraday breakout', INTRADAY_BREAKDOWN: 'Intraday breakdown',
};
export const familyName = f => FAMILY_NAMES[f] || String(f || '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
export const rupees = v => (v == null ? 'unknown' : `${v < 0 ? '−' : '+'}₹${Math.abs(Math.round(v)).toLocaleString('en-IN')}`);
export const pct = v => (v == null ? 'unknown' : `${Math.round(v * 100)}%`);
const tone = v => (v == null ? '' : v < 0 ? 'loss' : 'gain');
const VERDICT = {CERTIFIED: 'Certified', REJECTED: 'Failed holdout', NOT_CERTIFIED: 'Unproven'};
const RESULT = {T1_BEFORE_STOP: 'Target 1 before stop', STOP_FIRST: 'Stop first', NEITHER: 'Neither by the time limit'};
const INDEX = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
const when = iso => {
  const t = new Date(iso);
  return Number.isNaN(t.getTime()) ? 'unknown' : t.toLocaleString('en-IN', {timeZone: 'Asia/Kolkata', day: 'numeric', month: 'short', year: 'numeric', hour: '2-digit', minute: '2-digit', hour12: false});
};

/** T-1055 / T-1062: where an alert's moment opens. An index option: Insight Price vs OI on that day and strike with the
 * alert minute pinned. Anything else: the Charts page scrolled to the moment; the idea's levels are drawn only when they
 * are prices of that chart (a stock idea), never an option's premium on the underlying's chart. */
export function chartLink(idea, at, what) {
  const t = Date.parse(at || '');
  const option = Boolean(idea?.contract || idea?.strike);
  if (option && INDEX.has(idea?.symbol) && idea?.strike != null && Number.isFinite(t)) {
    const ist = new Date(t + 19800000).toISOString();
    const q = new URLSearchParams({view: 'pvo', index: idea.symbol, date: ist.slice(0, 10), strike: `${Number(idea.strike)}${idea.option_type || ''}`, at: ist.slice(11, 16)});
    return `/market-insight?${q.toString()}`;
  }
  const q = new URLSearchParams({symbol: idea?.symbol || '', kind: INDEX.has(idea?.symbol) ? 'index' : 'stock', at: at || '', replay: what || 'alert'});
  if (!option) for (const [k, v] of [['entry', idea?.entry], ['stop', idea?.stop], ['t1', idea?.targets?.[0]], ['t2', idea?.targets?.[1]]]) if (v != null) q.set(k, String(v));
  return `/chart?${q.toString()}`;
}

/** T-1056: a family's newest example wins and stops, newest first, each linked to the chart at its entry. */
export function exampleRows(ex) {
  return [...(ex?.wins || []).map(t => ({...t, kind: 'win'})), ...(ex?.losses || []).map(t => ({...t, kind: 'loss'}))]
    .sort((a, b) => String(b.entry_at).localeCompare(String(a.entry_at)))
    .map(t => {
      const option = Boolean(t.contract && t.contract !== t.symbol);   // option premiums: levels are not drawn on the underlying's chart
      return {
        key: `${t.kind}-${t.rank}-${t.entry_at}`, kind: t.kind, entry: when(t.entry_at), symbol: t.symbol, traded: t.contract || t.symbol,
        levels: `${[t.entry, t.stop, t.t1].map(v => (v == null ? '—' : Number(v).toFixed(2))).join(' · ')}${option ? ' (premium)' : ''}`,
        result: `${RESULT[t.outcome] || t.outcome}${t.exit_reason ? ` · ${String(t.exit_reason).toLowerCase().replace(/_/g, ' ')}` : ''}`,
        resultTone: t.kind === 'loss' ? 'loss' : 'gain', net: rupees(t.net_rupees), netTone: t.net_rupees < 0 ? 'loss' : 'gain',
        chart: chartLink(option ? {symbol: t.symbol, contract: t.contract, strike: t.strike, option_type: /(CE|PE)$/.exec(String(t.contract))?.[1] || ''}
          : {symbol: t.symbol, entry: t.entry, stop: t.stop, targets: [t.t1]}, t.entry_at, 'backtest trade'),
      };
    });
}

/** The nightly results card: state notes, the run stamp and one row per family and side. */
export function familiesView(data, istStamp) {
  if (!data) return null;
  // T-2079: one wording with the Desk banner (lib/ui-core/backtest-status.js)
  const status = backtestStatus(data.freshness, {olderRules: data.state === 'OLDER_VERSION'});
  const stale = status.kind !== 'current';
  const families = Array.isArray(data.families) ? data.families : [];
  return {
    status,
    runStamp: data.run?.finished_at ? {text: `${stale ? `${status.short[0].toUpperCase()}${status.short.slice(1)} · ` : ''}run ${istStamp(data.run.finished_at)}`, stale, title: data.freshness?.message || undefined} : null,
    unavailable: data.state === 'UNAVAILABLE' ? `Backtest results unavailable: ${data.reason}` : null,
    empty: data.state === 'EMPTY',
    older: data.state === 'OLDER_VERSION' ? String(data.older_note || '') : null,
    // T-1738: the server's plain line naming the data layers that stop before the newest session
    partial: data.freshness?.state === 'PARTIAL' ? String(data.freshness.data_coverage?.line || data.freshness.message || '') : null,
    basis: data.basis || null,
    rows: families.map(r => {
      const examples = (r.examples?.wins?.length || 0) + (r.examples?.losses?.length || 0);
      return {
        key: `${r.family}-${r.side}`, family: r.family, name: familyName(r.family), side: r.side,
        trades: Number(r.trades || 0).toLocaleString('en-IN'), net: rupees(r.expectancy_rs), netTone: tone(r.expectancy_rs),
        t1: pct(r.t1_rate), certification: r.certification, verdict: VERDICT[r.certification] || r.certification,
        sessions: r.from_session && r.to_session ? `${r.from_session.slice(0, 4)}–${r.to_session.slice(0, 4)}` : 'unknown',
        examplesLabel: examples ? `${r.examples.wins.length} wins · ${r.examples.losses.length} stops` : 'Examples',
        examples: exampleRows(r.examples),
      };
    }),
  };
}

// ── Test a day (T-1392 / T-1923: run history and report live on Backtest) ──────────────────────────────────────────
const RUN_STATE = {QUEUED: 'waiting for the night worker', RUNNING: 'running', DONE: 'finished', FAILED: 'failed', REFUSED: 'refused (change freeze)'};

/** The Backtest page's summary card: the newest Test-a-day run (GET /api/orchestrator/test-day/runs) in one line and
 *  where to run and read it. `error` = the read failed (403 while the session is live: its reason is shown). */
export function testDayCardView(body, error) {
  const run = Array.isArray(body?.runs) ? body.runs[0] : null;
  const s = run?.summary || null;
  return {
    label: body?.label || 'TEST / HISTORICAL REPLAY (SIMULATED)',
    line: error ? `Test a day is unavailable now: ${error}`
      : !run ? 'No day tested yet.'
        : `${run.session} · ${RUN_STATE[run.state] || String(run.state || 'unknown').toLowerCase()}`
          + (s ? ` · ${s.alerts} alert${s.alerts === 1 ? '' : 's'} · ${s.watch_only} watch only` : '')
          + (run.error ? ` · ${plainCode(run.error)}` : ''),   // T-2080: the failure in words
    state: run?.state || null,
    link: '/backtesting?tab=test-day',
  };
}

// ── the daily engine's runs (Research lab) ───────────────────────────────────────────────────────────────────────────
const present = value => (value == null ? 'Unavailable' : typeof value === 'object' ? JSON.stringify(value) : String(value));
const numeric = value => typeof value === 'number' && Number.isFinite(value);

/** Win rate, trades and profit factor of a run. The API's win_rate is a fraction; legacy winRate is a percent. */
export function runMetrics(run) {
  const metrics = run?.metrics || {};
  const winRate = numeric(metrics.win_rate) ? `${(metrics.win_rate * 100).toFixed(1)}%` : numeric(run?.winRate) ? `${run.winRate}%` : 'Unavailable';
  const trades = metrics.total_trades ?? (Array.isArray(run?.trades) ? run.trades.length : run?.trades ?? run?.count);
  const factor = metrics.profit_factor ?? run?.profitFactor;
  return [
    {key: 'win', label: 'Win rate', value: winRate},
    {key: 'trades', label: 'Trades', value: present(trades)},
    {key: 'factor', label: 'Profit factor', value: numeric(factor) ? factor.toFixed(2) : 'Unavailable'},
  ];
}

/** One saved run in the history list. */
export function savedRun(run, index, istStamp) {
  return {
    key: run.id ?? index, id: run.id, symbol: run.symbol || 'Symbol unavailable', strategy: run.strategyName || run.strategy || 'Strategy unavailable',
    span: `${run.startDate || 'Start unavailable'} → ${run.endDate || 'End unavailable'} · Saved ${istStamp(run.runTime) || 'time unavailable'}`,
    note: run.summary || run.note || null,
    metrics: run.metrics || run.winRate != null || run.trades != null || run.profitFactor != null ? runMetrics(run) : null,
  };
}

/** The saved-runs body ({runs} or {items}) as a list. */
export const runList = data => {
  const value = data?.runs ?? data?.items;
  return Array.isArray(value) ? value : [];
};

/** The result panel's heading line, span and metrics for a fresh or a saved run. */
export function resultView(result) {
  if (!result) return null;
  const {data, request} = result;
  return {
    title: result.title, symbol: data.symbol || request?.symbol || 'Symbol unavailable',
    span: request ? `${request.start_date} → ${request.end_date} · ${request.config.strategy_name}` : `${data.startDate || 'Start unavailable'} → ${data.endDate || 'End unavailable'}`,
    metrics: runMetrics(data), full: JSON.stringify(data, null, 2), settings: JSON.stringify(request || data.config || {}, null, 2),
  };
}

/** Checks the run form; returns the request or the problem in words (nothing is sent with a problem). */
export function runRequest({symbol, strategy, startDate, endDate, configText}) {
  let config;
  try { config = JSON.parse(configText); } catch (error) { return {error: error instanceof Error ? error.message : 'Check the run configuration'}; }
  if (!config || Array.isArray(config) || typeof config !== 'object') return {error: 'Configuration must be a JSON object.'};
  if (!String(symbol || '').trim() || !startDate || !endDate || startDate > endDate) return {error: 'Choose a symbol and a valid start/end date range.'};
  return {request: {symbol: symbol.trim().toUpperCase(), start_date: startDate, end_date: endDate, config: {...config, strategy_name: strategy.trim() || 'default'}}};
}

/** The knowledge publish line: publishing, or the server's counts once it finished. */
export function publishLine(response) {
  if (!response) return null;
  if (response.status === 'publishing') return 'Publishing to AIAD…';
  return `Publish: ${response.status || 'unknown'} · accepted ${present(response.published)} · rejected ${present(response.rejected)}${response.detail ? ` · ${response.detail}` : ''}. AIAD indexes them for search.`;
}

// ── My strategies (T-1245) ───────────────────────────────────────────────────────────────────────────────────────────
/** The newest night run per strategy (the server lists runs newest first) and whether the active limit is reached. */
export function strategyRuns(runs = []) {
  const out = {};
  for (const run of runs || []) if (!out[run.strategy_id]) out[run.strategy_id] = run;
  return out;
}
export const activeLimitReached = list => (list?.active ?? 0) >= (list?.max_active ?? 5);
