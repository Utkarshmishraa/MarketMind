// T-1227: the Backtest page's shared mapper (T-3273: the family names, money words, example trades and the user
// strategies' night runs) into the words and formatted numbers the page shows. Formatting only: every figure, verdict and state arrives
// from the server; unknown stays "unknown" (never 0). Replay / research figures only; nothing here approves a trade.

import {percentOf, sentenceMoney} from '@/lib/ui-core/money.js';
import {alertChartHref} from '@/lib/alert-chart-link';
import {istDateTimeLong} from '@/lib/ist-format';
import {plainLabel} from '@/lib/ui-core/plain-words.js';   // Part 9: the one alert -> Charts link

// ── nightly results per idea type (T-1021, T-1056, T-1063) ─────────────────────────────────────────────────────────
// UI spec RR2 (16 Nov: "Trial banknifty st30", "Trial nifty orb60", "S02 trend pullback" on Research): the register ids
// of core/config/family_basis.yaml and research_strategies.yaml in words (their labels there, shortened).
// WP-1: use lib/plain-words.js (the display-name map, X10) for these family names once it has them; then delete this map.
const FAMILY_NAMES = {
  STAGED_BREAKOUT: 'Staged breakout', STAGED_BREAKDOWN: 'Staged breakdown',
  INTRADAY_BREAKOUT: 'Intraday breakout', INTRADAY_BREAKDOWN: 'Intraday breakdown',
  TRIAL_NIFTY_ORB60: 'NIFTY 60-min opening range (trial)', TRIAL_NIFTY_GAPDOWN_GO: 'NIFTY gap-down continuation (trial)',
  TRIAL_BANKNIFTY_ST30: 'BANKNIFTY Supertrend 30 min (trial)',
  S01_ORB: 'Opening range breakout', S02_TREND_PULLBACK: 'Trend pullback', S03_VOL_COMPRESSION: 'Quiet-range breakout',
};
// UI spec RP1 (16 Nov: "Scenario s2a", "Scenario s3" on Research › Paper): the options lane's scenario families
// (SCENARIO_<id>, core/ideas/ideas/option_lane) by their names in core/config/ideas.yaml option_lane.scenarios.
// WP-1: use lib/plain-words.js (the display-name map, X10) once it has the scenario names; then delete this map.
const SCENARIO_NAMES = {B1: 'Bullish trend continuation', R: 'Range', D: 'Bearish trend continuation', B2: 'Bullish pullback completion',
  B3: 'Bullish breakout or reversal', S1: 'Bearish trend day', S2A: 'Pullback short in a bullish market', S2B: 'Pullback completion',
  S3: 'Bearish breakdown after consolidation', R1: 'Range mean reversion', R2: 'Consolidation breakout', R3: 'Failed breakout or breakdown',
  T1: 'Trend change'};
/** A lane scenario's name ("S2A" -> "Pullback short in a bullish market"), or null when it is not a known id. */
export const scenarioName = id => SCENARIO_NAMES[String(id || '').toUpperCase()] || null;
// a My strategy record whose setup is no longer in my_strategies.yaml (the server sends no name for it):
// MY_DEMA_10_20_15_BREAKDOWN -> "DEMA 10/20, 15 min breakdown (my strategy)"
const MY_SETUP = /^MY_(D?EMA)_(\d+)_(\d+)_(\d+)_(BREAKOUT|BREAKDOWN)$/;
function derivedName(f) {
  const key = String(f || '').toUpperCase();
  const lane = /^SCENARIO_(\w+)$/.exec(key);
  if (lane && scenarioName(lane[1])) return `${scenarioName(lane[1])} (lane)`;
  const my = MY_SETUP.exec(key);
  return my ? `${my[1]} ${my[2]}/${my[3]}, ${my[4]} min ${my[5].toLowerCase()} (my strategy)` : null;
}
// T-3406: any other family through the one plain-words map (INTRADAY_44EMA_PULLBACK -> '44 EMA pullback (intraday)', EMA kept
// upper case), never its register id with the underscores dropped
export const familyName = f => FAMILY_NAMES[f] || FAMILY_NAMES[String(f || '').toUpperCase()] || derivedName(f) || plainLabel(String(f || ''));
// T-2507 audit M5: the shared formats (lib/ui-core/money.js); a missing figure reads "unknown" on this page
export const moneyOrUnknown = v => (v == null ? 'unknown' : sentenceMoney(v, {sign: true}));
export const shareOrUnknown = v => (v == null ? 'unknown' : percentOf(v));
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
  // T-3607: the lot NSE printed for that contract on or before the trade day (F&O bhavcopy, from 8 Jul 2024)
  NSE_FO_BHAVCOPY_LOT: 'NSE lot of that contract on that day',
  NSE_FO_BHAVCOPY_LOT_NEAREST_EXPIRY: 'NSE lot of the nearest listed expiry on that day',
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

// ── My strategies (T-1245) ───────────────────────────────────────────────────────────────────────────────────────────
/** The newest night run per strategy (the server lists runs newest first) and whether the active limit is reached. */
export function strategyRuns(runs = []) {
  const out = {};
  for (const run of runs || []) if (!out[run.strategy_id]) out[run.strategy_id] = run;
  return out;
}
export const activeLimitReached = list => (list?.active ?? 0) >= (list?.max_active ?? 5);
