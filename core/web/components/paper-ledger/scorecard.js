// Owner 12 Nov 2026 ("verify how many alerts were fired today, how many were successful, how many lost and how many are
// still active"): the words of Backtest > Paper's "Lane alerts: session scorecard" card. Pure. Input: GET
// /api/ideas/paper-scorecard (the nightly backtest.research.scorecard file, trimmed); every figure is the server's and
// nothing is computed here. SIMULATED / PAPER: the paper column is the paper ledger's; base and stress are the
// execution-aware replay (ask in, bid out, measured spread, slippage), shown side by side, never blended.
import {sentenceMoney} from '../../lib/ui-core/money.js';
import {istDate} from '../../lib/ist-format.js';
import {familyName, scenarioName} from '../backtesting/model.js';

export const SCORECARD_TITLE = 'Lane alerts: session scorecard';
export const SCORECARD_NOTE = 'Simulated and paper: no order placed';
// T-3746 (2): the track record by kind of option (index options and stock options), the nightly card's own split
const SPLIT_WORDS = {scenario: 'By scenario', regime: 'By NIFTY trend', family: 'By idea type', kind: 'By kind of option'};
const REGIME_WORDS = {uptrend: 'Uptrend', downtrend: 'Downtrend', sideways: 'Sideways', unknown: 'Trend unknown'};
const isNum = v => typeof v === 'number' && Number.isFinite(v);
const toneOf = v => (!isNum(v) || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');

/** One table row from one block of the card (totals or a split group). */
export function scoreRow(name, b = {}) {
  return {name, alerts: b.alerts ?? 0, t1: b.t1 ?? 0, stopped: b.stopped ?? 0, timeUp: b.time_positive ?? 0,
    timeDown: b.time_negative ?? 0, open: b.open ?? 0, unknown: b.unknown ?? 0,
    paper: sentenceMoney(b.paper_net, {sign: true}), paperTone: toneOf(b.paper_net),
    win: isNum(b.base?.win) ? `${Math.round(b.base.win * 100)}%` : '—',   // the share of judged alerts that made money at base prices
    base: sentenceMoney(b.base?.net, {sign: true}), baseTone: toneOf(b.base?.net), stress: sentenceMoney(b.stress?.net, {sign: true}), stressTone: toneOf(b.stress?.net)};
}

function groupName(key, g) {
  if (key === 'regime') return REGIME_WORDS[g] || g;
  if (key === 'family') return familyName(g);
  // UI spec RP1: a scenario by its name, never its id. T-3963 (live 19 Nov 2026: 'By scenario: Scenario / Scenario', the
  // groups EXPERIMENTAL and My strategy): a group that is not a scenario code keeps its own words, never the bare
  // word 'Scenario' (an all-capitals key in sentence case)
  if (key === 'scenario') return scenarioName(g, groupWords(g));
  return g;
}

/** A split group's own name in words: 'EXPERIMENTAL' -> 'Experimental'; words stay ('My strategy'). */
export const groupWords = g => (/^[A-Z0-9_]+$/.test(String(g || '')) ? String(g).replace(/_/g, ' ').toLowerCase().replace(/^./, c => c.toUpperCase()) : String(g || ''));

/** The card's view: state 'na' (no read), 'empty' (no scorecard yet) or 'rows'. */
export function scorecardView(body) {
  if (!body || body.status === 'UNAVAILABLE') return {state: 'na', reason: body?.reason || 'the scorecard read did not answer'};
  if (body.status !== 'OK') return {state: 'empty', text: body.reason || 'No session scorecard yet'};
  const total = scoreRow('All alerts', body.totals);
  const splits = Object.entries(body.splits || {}).filter(([k]) => SPLIT_WORDS[k]).map(([k, groups]) => ({
    key: k, label: SPLIT_WORDS[k], rows: Object.entries(groups || {}).map(([g, b]) => scoreRow(groupName(k, g), b))}));
  return {state: 'rows', title: `${SCORECARD_TITLE}, ${istDate(body.session) || body.session}`, note: SCORECARD_NOTE,
    total, splits, headline: `${total.alerts} alerts · ${total.t1} reached target 1 · ${total.stopped} stopped · ` +
      `${total.timeUp + total.timeDown} time exit · ${total.open} still open`,
    basis: 'One lot each, after costs, to the plan exit. Paper: the paper ledger. ' +
      'Base and stress: bought at the ask, sold at the bid with the measured spread and slippage. ' +
      'Stress: a wider spread and a late entry.'};
}
