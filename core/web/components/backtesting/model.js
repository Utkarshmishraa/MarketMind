// T-1227: the Backtest page's mapper. It turns GET /api/ideas/backtest/families, GET
// /api/ideas/test-day/runs (T-1392), and the user strategies' night
// runs into the words and formatted numbers the page shows. Formatting only: every figure, verdict and state arrives
// from the server; unknown stays "unknown" (never 0). Replay / research figures only; nothing here approves a trade.

import {backtestStatus} from '@/lib/ui-core/backtest-status.js';
import {percentOf, sentenceMoney} from '@/lib/ui-core/money.js';
import {alertChartHref} from '@/lib/alert-chart-link';
import {istDateTimeLong} from '@/lib/ist-format';   // Part 9: the one alert -> Charts link

// ── nightly results per idea type (T-1021, T-1056, T-1063) ─────────────────────────────────────────────────────────
const FAMILY_NAMES = {
  STAGED_BREAKOUT: 'Staged breakout', STAGED_BREAKDOWN: 'Staged breakdown',
  INTRADAY_BREAKOUT: 'Intraday breakout', INTRADAY_BREAKDOWN: 'Intraday breakdown',
};
export const familyName = f => FAMILY_NAMES[f] || String(f || '').toLowerCase().replace(/_/g, ' ').replace(/^\w/, c => c.toUpperCase());
// T-2507 audit M5: the shared formats (lib/ui-core/money.js); a missing figure reads "unknown" on this page
export const moneyOrUnknown = v => (v == null ? 'unknown' : sentenceMoney(v, {sign: true}));
export const shareOrUnknown = v => (v == null ? 'unknown' : percentOf(v));
const tone = v => (v == null ? '' : v < 0 ? 'loss' : 'gain');
// T-2507 (design 8.3): "Certified" is "Passed all tests" on screen; spec 6.7: no "Unproven" next to a figure
const VERDICT = {CERTIFIED: 'Passed all tests', REJECTED: 'Failed holdout', NOT_CERTIFIED: 'Not passed yet'};
const RESULT = {T1_BEFORE_STOP: 'Target 1 before stop', STOP_FIRST: 'Stop first', NEITHER: 'Neither by the time limit'};
// the one IST date-time format (lib/ist-format.js): "1 Oct 2026, 10:15"; a missing or bad time reads "unknown"
const when = iso => (iso ? istDateTimeLong(iso) : '') || 'unknown';

/** T-1055 / T-1062 / Part 9 (owner 4 Nov 2026: one navigation path): where an alert's moment opens: the Charts page
 * through the one alert link (lib/alert-chart-link.js): an option's own chart (paired with its underlying) or the stock,
 * the moment centred and marked; the idea's levels are drawn only when they are prices of the opened chart (a stock idea),
 * never an option's premium on the underlying's chart. */
export function chartLink(idea, at, what) {
  const option = Boolean(idea?.contract && idea.contract !== idea.symbol);
  return alertChartHref({symbol: idea?.symbol, contract: option ? idea.contract : null, strike: idea?.strike, optionType: idea?.option_type,
    expiry: idea?.expiry, timeframe: idea?.timeframe, at, what: what || 'alert',
    ...(option ? {} : {entry: idea?.entry, stop: idea?.stop, t1: idea?.targets?.[0], t2: idea?.targets?.[1]})});
}

// T-2869 (live 5 Nov: example rows had no lot-size basis): what each example's lot is, from the engine's
// lot_size_basis (backtest/core/engine.py dated_lot; an _UNVALIDATED suffix = the lot row has no primary source yet)
const LOT_BASIS = {
  CONTRACT: 'the real contract’s lot',
  DATED_LOT: 'historical NSE lot of that expiry',
  CURRENT_CATALOGUE: 'today’s lot (no historical lot on record)',
  NOTIONAL: 'notional size (no lot)',
};
/** "Lot 75 · historical NSE lot of that expiry"; a run stored before the basis was kept says so (never a guess). */
export function lotWords(t) {
  const lot = Number(t?.lot_size);
  const size = Number.isFinite(lot) && lot > 0 ? `Lot ${lot.toLocaleString('en-IN')}` : 'Lot unknown';
  const raw = String(t?.lot_size_basis || (t?.layer === 'REAL_OPTION' ? 'CONTRACT' : ''));
  const unvalidated = raw.endsWith('_UNVALIDATED');
  const words = LOT_BASIS[raw.replace(/_UNVALIDATED$/, '')];
  if (!words) return `${size} · lot basis not recorded in this run (stored from the next nightly run)`;
  return `${size} · ${words}${unvalidated ? ', source not yet verified' : ''}`;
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
        lot: lotWords(t),
        result: `${RESULT[t.outcome] || t.outcome}${t.exit_reason ? ` · ${String(t.exit_reason).toLowerCase().replace(/_/g, ' ')}` : ''}`,
        resultTone: t.kind === 'loss' ? 'loss' : 'gain', net: moneyOrUnknown(t.net_rupees), netTone: t.net_rupees < 0 ? 'loss' : 'gain',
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
        trades: Number(r.trades || 0).toLocaleString('en-IN'), net: moneyOrUnknown(r.expectancy_rs), netTone: tone(r.expectancy_rs),
        t1: shareOrUnknown(r.t1_rate), certification: r.certification, verdict: VERDICT[r.certification] || r.certification,
        sessions: r.from_session && r.to_session ? `${r.from_session.slice(0, 4)}–${r.to_session.slice(0, 4)}` : 'unknown',
        examplesLabel: examples ? `${r.examples.wins.length} wins · ${r.examples.losses.length} stops` : 'Examples',
        examples: exampleRows(r.examples),
      };
    }),
  };
}

// ── My strategies (T-1245) ───────────────────────────────────────────────────────────────────────────────────────────
/** The newest night run per strategy (the server lists runs newest first) and whether the active limit is reached. */
export function strategyRuns(runs = []) {
  const out = {};
  for (const run of runs || []) if (!out[run.strategy_id]) out[run.strategy_id] = run;
  return out;
}
export const activeLimitReached = list => (list?.active ?? 0) >= (list?.max_active ?? 5);
