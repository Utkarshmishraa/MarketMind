// T-2491 (owner 30 Oct 2026 night: numbers first, one family = one row, nothing twice): Backtest › Paper on the one
// layout. Pure (unit-tested in tests/t2491-backtest-board.test.jsx). Inputs are the existing reads only: GET
// paper-ledger?kind=LIVE|REPLAY (server-scored cells: n, hits, the server's Wilson range, mean R after costs, gate,
// split) and GET outside-calls (MarketMind's own paper ideas next to pasted OUTSIDE CALLs, per span and per month). It
// groups, ranks and words the server's figures; no statistic is computed here (unknown stays unknown). PAPER /
// SIMULATED and OUTSIDE CALL labels stay; nothing here approves, sizes or places a trade.
import {kpiMoney, percentOf, sentenceMoney} from '../../lib/ui-core/money.js';
import rFormat from '../../lib/r-format.js';
import {istStamp} from '../../lib/ist-format.js';
import {familyName} from '../backtesting/model.js';
import {cellTestId, cellView} from './model.js';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const toneOf = v => (num(v) === null || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');
const STALE_AFTER_S = 36 * 3600;   // the paper scores are built once a session: a day and a half old is stale
const SPLIT = {development: 'Development', holdout: 'Holdout', embargo: 'Embargo'};
export const splitWord = s => SPLIT[s] || (s ? String(s).replace(/_/g, ' ') : 'Split not recorded');

/** Paper results: total scored LIVE trades; the minimum is a sample requirement, never a denominator. */
export function paperKpi(paper, errors = {}) {
  const help = 'Live paper trades scored by the server, against the minimum sample before a result means anything.';
  const source = 'paper-ledger cells[].n vs min_n';
  if (paper === undefined && !errors.paper) return {id: 'paper', label: 'Paper results', value: null, loading: true, help, source};
  if (!paper || paper.status === 'UNAVAILABLE') return {id: 'paper', label: 'Paper results', value: null, reason: paper?.reason || 'the paper ledger did not answer', help, source};
  const cells = list(paper.cells);
  const n = cells.reduce((s, c) => s + (num(c.n) || 0), 0);
  const min = num(paper.min_n);
  const enough = cells.filter(c => c.status !== 'INSUFFICIENT_SAMPLE').length;
  const built = list(paper.runs).at(-1)?.built_at || null;
  return {id: 'paper', label: 'Paper results', value: String(n), unit: 'trades',
    change: min === null ? 'minimum not reported' : `minimum ${min} to judge`, state: enough ? 'info' : 'act',
    asOf: built, staleAfterS: STALE_AFTER_S,
    help: `${help} ${enough} of ${cells.length} families have enough; the minimum applies to each family result.${enough ? '' : ' Too few to judge.'}`, source};
}

/**
 * The Paper KPI strip: scored trades, MarketMind's paper net after costs over the span, its hit rate against the
 * break-even rate the server gives, when the scores were built, and the replay studies (kept apart from live paper).
 * `live` / `replay` / `outside` are the read bodies (undefined while not read, null when the read failed).
 */
export function paperKpis({live, replay, outside, errors = {}}) {
  const help = 'Server-scored paper rows; replay stays separate from LIVE.';
  const ok = live && live.status !== 'UNAVAILABLE';
  const built = ok ? list(live.runs).at(-1)?.built_at || null : null;
  const mm = outside?.status === 'OK' ? outside.marketmind?.live || null : null;
  const score = mm?.score || null;
  const outsideWhy = errors.outside ? 'the outside-call comparison did not answer' : outside && outside.status !== 'OK' ? outside.reason || 'no comparison yet' : null;
  const wait = (id, label, source, why) => (why ? {id, label, value: null, reason: why, help, source} : {id, label, value: null, loading: true, help, source});
  const net = num(mm?.net_rupees_1_lot_total);
  const hit = num(score?.hit_rate);
  const be = num(score?.break_even_after_costs);
  const weeks = outside?.weeks || 4;
  const replayCells = list(replay?.cells);
  return [
    paperKpi(errors.paper && !live ? null : live, {paper: errors.paper}),
    mm ? {id: 'net', label: 'Paper net', value: net === null ? null : kpiMoney(net, {sign: true}), reason: net === null ? 'nothing priced yet' : undefined,
      change: `${weeks} wk · 1 lot`, changeValue: net ?? undefined, changeKind: 'money', state: 'info',
      help: `PAPER / SIMULATED: MarketMind's paper ideas over the last ${weeks} weeks, 1 lot each, after costs (${mm.priced ?? 0} priced of ${mm.calls ?? 0}).`,
      source: 'outside-calls marketmind.live.net_rupees_1_lot_total'} : wait('net', 'Paper net', 'outside-calls marketmind.live', outsideWhy),
    mm ? {id: 'hit', label: 'Target 1 first', value: hit === null ? null : (num(hit) === null ? null : percentOf(hit)),
      reason: hit === null ? (score?.status === 'INSUFFICIENT_SAMPLE' ? `too few decided (${score.n} of ${score.min_n})` : 'no rate given') : undefined,
      change: be === null ? 'break-even n/a' : `break-even ${(num(be) === null ? null : percentOf(be))}`, state: 'info',
      help: 'How often target 1 came before the stop on MarketMind\'s paper ideas, with the hit rate needed to break even after costs (both from the server).',
      source: 'marketmind.live.score.hit_rate, break_even_after_costs'} : wait('hit', 'Target 1 first', 'outside-calls marketmind.live.score', outsideWhy),
    ok ? {id: 'built', label: 'Scores built', value: built ? istStamp(built)?.split(', ').at(-1)?.replace(' IST', '') || 'Unknown' : 'Not built', state: live.freshness?.stale ? 'act' : 'ok',
      change: live.freshness?.stale ? 'last scores kept' : 'current', asOf: built, staleAfterS: STALE_AFTER_S, help: 'When the server last scored the paper rows', source: 'paper-ledger runs[-1].built_at, freshness.stale'}
      : wait('built', 'Scores built', 'paper-ledger runs', errors.paper ? 'the paper ledger did not answer' : live?.status === 'UNAVAILABLE' ? live.reason || 'no scores' : null),
    replay ? {id: 'replay', label: 'Replay studies', value: replay.status === 'UNAVAILABLE' ? null : String(replayCells.length), reason: replay.status === 'UNAVAILABLE' ? replay.reason || 'no replay scores' : undefined,
      change: 'REPLAY / SIMULATED', state: 'info', help: 'Replay-scored cells, kept apart from live paper', source: 'paper-ledger?kind=REPLAY cells.length'}
      : wait('replay', 'Replay studies', 'paper-ledger?kind=REPLAY', errors.replay ? 'the replay scores did not answer' : null),
  ];
}

/** One scored cell (family x rule x gate x split) in figures: sample, hit rate and its range, mean R after costs. */
export function cellFigures(cell, kind = 'LIVE') {
  const v = cellView(cell);
  const judged = cell.status !== 'INSUFFICIENT_SAMPLE';
  const mean = num(cell.expectancy_r?.mean);
  return {key: `${cell.family}|${cell.rule_version_id || cell.rule_version}|${cell.gate_verdict}|${cell.split}`, testId: cellTestId(cell, kind),
    split: splitWord(cell.split), gate: cell.gate_verdict || 'not recorded', rule: cell.rule_version || 'not recorded',
    n: num(cell.n) ?? 0, min: num(cell.min_n), judged, sample: v.sample, result: v.result, interval: v.interval,
    hit: judged ? (num(cell.hit_rate) === null ? null : percentOf(cell.hit_rate)) : null, breakEven: (num(cell.break_even_after_costs) === null ? null : percentOf(cell.break_even_after_costs)), noSkill: (num(cell.no_skill_rate) === null ? null : percentOf(cell.no_skill_rate)),
    r: mean === null ? null : rFormat.rText(mean), tone: toneOf(mean), note: cell.note || null};
}

/**
 * ONE row per idea family (its cells grouped): trades scored, how many of its scores have enough trades to judge, and
 * the judged scores' mean R after costs (signed, coloured). Families with a judged score first, then by trades.
 */
export function familyScoreRows(body, kind = 'LIVE') {
  const by = new Map();
  for (const cell of list(body?.cells)) {
    const k = String(cell.family || 'UNKNOWN');
    if (!by.has(k)) by.set(k, []);
    by.get(k).push(cellFigures(cell, kind));
  }
  return [...by.entries()].map(([family, cells]) => {
    const judged = cells.filter(c => c.judged).sort((a, b) => b.n - a.n);
    return {key: family, title: family === 'UNKNOWN' ? 'Unlabelled family' : familyName(family), cells, judged,
      n: cells.reduce((s, c) => s + c.n, 0), min: cells.find(c => c.min !== null)?.min ?? null,
      judgedText: `${judged.length} of ${cells.length} judgeable`};
  }).sort((a, b) => (b.judged.length > 0) - (a.judged.length > 0) || b.n - a.n || a.title.localeCompare(b.title));
}

/** One side of the outside comparison as a tile: its net after costs first (signed, coloured), then calls and decided. */
export function sideTile(name, side, {month = false} = {}) {
  if (!side) return {name, net: null, netText: 'No paper rows yet', tone: 'none', sub: '', words: ''};
  const net = num(side.net_rupees_1_lot_total);
  const decided = (num(side.t1_first) || 0) + (num(side.stop_first) || 0) + (num(side.expired) || 0);
  const v = side.score ? cellView(side.score) : null;
  return {name, net, netText: net === null ? 'nothing priced' : sentenceMoney(net, {sign: true}), tone: toneOf(net),
    sub: `${side.calls} ${side.calls === 1 ? 'call' : 'calls'} · ${decided} decided`,
    words: month ? side.hit_rate_words || '' : v ? v.result : '',
    perCall: num(side.net_rupees_1_lot_average) === null ? null : `${sentenceMoney(side.net_rupees_1_lot_average, {sign: true})} per call`,
    interval: month ? null : v?.interval || null};
}

const MIN_DECIDED = 30;   // the server's own hit-rate floor (outside_calls: "it needs at least 30"), named, not judged here
/** Which side made more per call after costs in one month (figures only, never advice); flagged when the sample is small. */
export function bestPerCall(month) {
  const sides = [...list(month?.sources).map(s => ({name: `Outside: ${s.source}`, s})),
    ...(month?.marketmind?.live ? [{name: 'MarketMind ideas', s: month.marketmind.live}] : [])];
  const priced = sides.filter(x => num(x.s.net_rupees_1_lot_average) !== null);
  if (priced.length < 2 || !priced.some(x => x.name === 'MarketMind ideas')) return 'Not enough priced calls on both sides to compare yet.';
  const best = [...priced].sort((a, b) => b.s.net_rupees_1_lot_average - a.s.net_rupees_1_lot_average)[0];
  const few = priced.some(x => (num(x.s.t1_first) || 0) + (num(x.s.stop_first) || 0) + (num(x.s.expired) || 0) < MIN_DECIDED);
  return `More per call after costs: ${best.name} (${sentenceMoney(best.s.net_rupees_1_lot_average, {sign: true})})${few ? `; under ${MIN_DECIDED} decided on a side, may be luck` : ''}.`;
}
