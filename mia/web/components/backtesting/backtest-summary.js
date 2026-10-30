// T-2447 (owner 30 Oct 2026: Backtest "answer first"): the summary cards over the detailed Backtest results. Pure
// (unit-tested in tests/t2447-backtest-summary.test.js). Inputs are existing reads only: GET backtest/families (the
// family figures, certification, freshness and judged_exit (T-2421)) and GET outside-calls with months=1 (T-2433); the
// closest-to-certified card (T-2432) is reused as it is. No new verdict rule: it sorts, counts and words the server's
// figures; unknown stays unknown (never 0). Replay / paper figures keep their labels; nothing here approves a trade.
import {familyName, rupees} from './model';
import {shortDay} from './backtest-screens';
import {backtestStatus} from '@/lib/ui-core/backtest-status.js';
import {sentenceMoney} from '@/lib/ui-core/money.js';

const fmtRupees = v => sentenceMoney(v, {sign: true});   // the one money rule (T-2376): whole rupees with the sign

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => Number(n || 0).toLocaleString('en-IN');
const CERT_WORDS = {CERTIFIED: 'certified', REJECTED: 'failed its one holdout test', NOT_CERTIFIED: 'not certified yet'};

/** The exit the figures judge (T-2421), in one sentence; an older-rules answer may have judged another exit. */
export function exitLine(body) {
  const exit = body?.judged_exit ? String(body.judged_exit) : null;
  if (!exit) return 'This answer does not say which exit the figures judge.';
  return body?.state === 'OLDER_VERSION'
    ? `The rules now judge the ${exit}; these figures were built for older rules, which may have judged another exit.`
    : `Figures judge the ${exit}, after costs.`;
}

/** One family and side as a summary row: its long-run figure after costs, trades and certification state. */
function familyRow(f) {
  const e = num(f.expectancy_rs);
  const title = `${familyName(f.family)} · ${f.side}`;
  const cert = CERT_WORDS[f.certification] || 'certification not known';
  return {key: `${f.family}|${f.side}`, title, expectancy: e, cert,
    text: `${title}: ${rupees(e)} per trade after costs over ${count(f.trades)} trades · ${cert}`};
}

/**
 * What works and what does not, from the families' long-run figures (the gate's basis): made money after costs
 * (best first) and lost money (worst first). A family with no figure is counted as not tested, never as a loss.
 */
export function familyVerdicts(body) {
  const rows = list(body?.families).map(familyRow);
  const tested = rows.filter(r => r.expectancy !== null);
  return {
    works: tested.filter(r => r.expectancy > 0).sort((a, b) => b.expectancy - a.expectancy || a.title.localeCompare(b.title)),
    doesNot: tested.filter(r => r.expectancy < 0).sort((a, b) => a.expectancy - b.expectancy || a.title.localeCompare(b.title)),
    even: tested.filter(r => r.expectancy === 0).length,
    untested: rows.length - tested.length,
    total: rows.length,
  };
}

/** How current the results are and which rules built them (the one T-2079 wording), with the run time. */
export function freshnessView(body, istStamp = v => v) {
  const older = body?.state === 'OLDER_VERSION';
  const status = backtestStatus(body?.freshness, {olderRules: older});
  return {
    kind: status.kind, tone: status.tone, text: `${status.text}.`,
    through: shortDay(body?.freshness?.covered_through),
    rules: older ? 'Built for an older version of the rules; the rebuild runs after the close.' : 'Built for the rules in force now.',
    run: body?.run?.finished_at ? `Last run finished ${istStamp(body.run.finished_at)}.` : 'Run time not reported.',
    exit: exitLine(body),
  };
}

const decided = s => (num(s?.t1_first) || 0) + (num(s?.stop_first) || 0) + (num(s?.expired) || 0);
const MIN_DECIDED = 30;   // the server's own hit-rate floor (outside_calls: "it needs at least 30"), named, not judged here

/**
 * T-2433 in short: this month's newest block, each outside source next to MarketMind's paper ideas: calls, the
 * server's hit-rate words and the net after costs, then which side made more per call (figures only, never advice).
 */
export function outsideSummary(data) {
  if (!data) return {state: 'loading', lines: []};
  if (data.status !== 'OK') return {state: 'na', reason: data.reason || 'the outside-call comparison did not answer', lines: []};
  const month = list(data.monthly)[0];
  if (!month) return {state: 'empty', lines: ['No outside call this month.']};
  const sides = [...list(month.sources).map(s => ({name: `Outside: ${s.source}`, s})),
    ...(month.marketmind?.live ? [{name: 'MarketMind ideas', s: month.marketmind.live}] : [])];
  if (!list(month.sources).length) return {state: 'empty', month: month.month, lines: ['No outside call this month.']};
  const lines = sides.map(({name, s}) => `${name}: ${count(s.calls)} ${s.calls === 1 ? 'call' : 'calls'} · ${s.hit_rate_words || 'hit rate not given'} · `
    + `${num(s.net_rupees_1_lot_total) === null ? 'nothing priced yet' : `${fmtRupees(s.net_rupees_1_lot_total)} after costs, 1 lot each`}`);
  const priced = sides.filter(x => num(x.s.net_rupees_1_lot_average) !== null);
  let compare = 'Not enough priced calls on both sides to compare yet.';
  if (priced.length >= 2 && priced.some(x => x.name === 'MarketMind ideas')) {
    const best = [...priced].sort((a, b) => b.s.net_rupees_1_lot_average - a.s.net_rupees_1_lot_average)[0];
    const few = priced.some(x => decided(x.s) < MIN_DECIDED);
    compare = `More per call after costs this month: ${best.name} (${fmtRupees(best.s.net_rupees_1_lot_average)} per call)`
      + `${few ? `; fewer than ${MIN_DECIDED} decided calls on a side, so this may be luck` : ''}.`;
  }
  return {state: 'ok', month: month.month, lines, compare};
}

/**
 * The summary cards in reading order (T-1473: act now, then watch, then info): a freshness problem first; then what
 * works, what does not, closest to certified (T-2432) and outside calls (T-2433); a current freshness card last. The
 * freshness card keeps the id of the retired "Rules version" card (`version`): it now carries that line too.
 */
export function backtestSummary({families, outside, istStamp = v => v} = {}) {
  if (!families || families.state === 'UNAVAILABLE') return null;
  const fresh = freshnessView(families, istStamp);
  const verdicts = familyVerdicts(families);
  const freshCard = {id: 'version', urgency: fresh.tone === 'act' ? 'act' : 'info'};
  const cards = [
    {id: 'sum-works', urgency: 'info'},
    {id: 'sum-not', urgency: 'info'},
    {id: 'closest', urgency: 'info'},
    {id: 'sum-outside', urgency: 'info'},
  ];
  const order = freshCard.urgency === 'act' ? [freshCard, ...cards] : [...cards, freshCard];
  return {order: order.map(c => c.id), urgency: Object.fromEntries(order.map(c => [c.id, c.urgency])),
    fresh, verdicts, outside: outsideSummary(outside)};
}

