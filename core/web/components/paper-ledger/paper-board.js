// T-2491 (owner 30 Oct 2026 night: numbers first, one family = one row, nothing twice): Research › Paper on the one
// layout. Pure (unit-tested in tests/t2491-backtest-board.test.jsx). Inputs are the existing reads only: GET
// paper-ledger?kind=LIVE|REPLAY (server-scored cells: n, hits, the server's Wilson range, mean R after costs, gate,
// split; LIVE also sends ``recent``: MarketMind's own paper ideas of the last weeks). It groups, ranks and words the
// server's figures; no statistic is computed here (unknown stays unknown). PAPER / SIMULATED labels stay; nothing here
// approves, sizes or places a trade.
import {kpiMoney, percentOf} from '../../lib/ui-core/money.js';
import rFormat from '../../lib/r-format.js';
import {familyName} from '../backtesting/model.js';
import {cellTestId, cellView} from './model.js';
import {istDateWeekday} from '../../lib/ist-format.js';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const toneOf = v => (num(v) === null || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');
const STALE_AFTER_S = 36 * 3600;   // the paper scores are built once a session: a day and a half old is stale
// UI spec RP5 (16 Nov: "Development / Embargo / Holdout"): the study periods in plain words
const SPLIT = {development: 'Tuning period', holdout: 'Final test', embargo: 'Held back'};
export const splitWord = s => SPLIT[s] || (s ? String(s).replace(/_/g, ' ') : 'Split not recorded');

/** Paper results: the distinct LIVE paper ideas (the server's live_rows: one ledger row per idea); the cells' n summed is
 *  "scored observations", never called trades or ideas. The minimum is a sample requirement, never a denominator. */
// UI spec RP4 (16 Nov, Monday evening: "STALE · 3 d" on scores built after Friday's close, beside the card of Monday's
// session): the scores are built after each session's close, so outside the session the last build is the newest one
// there can be; the tile then shows no stale chip and says when it was built. In session the 36 h budget stands.
// `closed` = lib/data-freshness.ts marketClosed (the one off-market rule, X5).
export function paperKpi(paper, errors = {}, {closed = false} = {}) {
  const help = 'Live paper ideas scored by the server, against the minimum sample before a result means anything.';
  const source = 'paper-ledger live_rows; cells[].n summed as scored observations vs min_n';
  if (paper === undefined && !errors.paper) return {id: 'paper', label: 'Paper results', value: null, loading: true, help, source};
  if (!paper || paper.status === 'UNAVAILABLE') return {id: 'paper', label: 'Paper results', value: null, reason: paper?.reason || 'the paper ledger did not answer', help, source};
  const cells = list(paper.cells);
  const observed = cells.reduce((s, c) => s + (num(c.n) || 0), 0);
  const ideas = num(paper.live_rows);
  const min = num(paper.min_n);
  const enough = cells.filter(c => c.status !== 'INSUFFICIENT_SAMPLE').length;
  const built = list(paper.runs).at(-1)?.built_at || null;
  const minText = min === null ? 'minimum not reported' : `minimum ${min} to judge`;
  const head = ideas === null ? {value: String(observed), unit: 'scored observations', change: minText}
    : {value: String(ideas), unit: ideas === 1 ? 'idea' : 'ideas', change: `${observed} scored observations · ${minText}`};
  const builtDay = built ? istDateWeekday(built) : '';
  return {id: 'paper', label: 'Paper results', ...head, ...(closed && builtDay ? {change: `${head.change} · built ${builtDay}`} : {}),
    state: enough ? 'info' : 'act', closed,
    asOf: built, staleAfterS: STALE_AFTER_S, stale: Boolean(paper.freshness?.stale),   // T-2507: the old Scores built tile's "last scores kept"
    help: `${help} ${enough} of ${cells.length} idea types have enough (per type).${enough ? '' : ' Too few to judge.'}`, source};
}

/**
 * The Paper KPI strip: scored trades, MarketMind's paper net after costs over the span, how often it hit Target 1
 * before the stop against the break-even rate the server gives, and the replay studies (kept apart from live paper).
 * T-2507 (design 8.2): "Scores built" left the strip; the build time is each KPI's age (paperKpi asOf).
 * `live` / `replay` are the read bodies (undefined while not read, null when the read failed); the net and hit KPIs
 * read the LIVE body's ``recent`` block (MarketMind's own paper ideas of the last weeks, server-scored).
 */
// T-3406 (review 12 Nov: the tile label 'Hit Target 1 before the stop' was cut off on a narrow tile): a short label, the
// full sentence in the tile's help
export const HIT_LABEL = 'Target 1 first';

/** T-3406 (review 12 Nov: the same ALL-CAPS source label on every card under the page's own banner): a card whose label
 * is the page banner's shows none of its own; a card from another source (Performance's paper rows under Replay scores)
 * keeps its label. */
export function withoutPageLabel(cards, label) {
  return (cards || []).map(c => (c && c.provenance === label ? {...c, provenance: undefined} : c));
}

export function paperKpis({live, replay, errors = {}, closed = false}) {
  const help = 'Server-scored paper rows; replay stays separate from LIVE.';
  const mm = live?.status === 'OK' ? live.recent || null : null;
  const score = mm?.score || null;
  const liveWhy = errors.paper ? 'the paper ledger did not answer' : live && live.status !== 'OK' ? live.reason || 'no paper scores yet'
    : live && !live.recent ? 'no recent paper figures yet' : null;
  const wait = (id, label, source, why) => (why ? {id, label, value: null, reason: why, help, source} : {id, label, value: null, loading: true, help, source});
  const net = num(mm?.net_rupees_1_lot_total);
  const hit = num(score?.hit_rate);
  const be = num(score?.break_even_after_costs);
  const weeks = mm?.weeks || 4;
  const replayCells = list(replay?.cells);
  return [
    paperKpi(errors.paper && !live ? null : live, {paper: errors.paper}, {closed}),
    mm ? {id: 'net', label: 'Paper net', value: net === null ? null : kpiMoney(net, {sign: true}), reason: net === null ? 'nothing priced yet' : undefined,
      change: `${weeks} wk · 1 lot`, changeValue: net ?? undefined, changeKind: 'money', state: 'info',
      help: `Paper (simulated) · last ${weeks} weeks · 1 lot each · after costs · ${mm.priced ?? 0} of ${mm.calls ?? 0} priced`,
      source: 'paper-ledger recent.net_rupees_1_lot_total'} : wait('net', 'Paper net', 'paper-ledger recent', liveWhy),
    mm ? {id: 'hit', label: HIT_LABEL, value: hit === null ? null : (num(hit) === null ? null : percentOf(hit)),
      reason: hit === null ? (score?.status === 'INSUFFICIENT_SAMPLE' ? `too few decided (${score.n} of ${score.min_n})` : 'no rate given') : undefined,
      change: be === null ? 'break-even n/a' : `break-even ${(num(be) === null ? null : percentOf(be))}`, state: 'info',
      help: 'How often paper ideas reached target 1 before the stop, against the break-even hit rate after costs',
      source: 'paper-ledger recent.score.hit_rate, break_even_after_costs'} : wait('hit', HIT_LABEL, 'paper-ledger recent.score', liveWhy),
    replay ? {id: 'replay', label: 'Replay studies', value: replay.status === 'UNAVAILABLE' ? null : String(replayCells.length), reason: replay.status === 'UNAVAILABLE' ? replay.reason || 'no replay scores' : undefined,
      change: 'REPLAY / SIMULATED', state: 'info', help: 'Replay-scored cells, kept apart from live paper', source: 'paper-ledger?kind=REPLAY cells.length'}
      : wait('replay', 'Replay studies', 'paper-ledger?kind=REPLAY', errors.replay ? 'the replay scores did not answer' : null),
  ];
}

// T-3100 (owner 6 Nov 2026: "Gate HOLD Rule equity-breakout-v1@33c10b48900f: why?"): what the backtest check said when the
// idea was recorded (paper ledger gate_verdict), in words; it is advisory (risk.yaml backtest_gate.mode) and held nothing
// back. The rule version shows its name, never its hash.
const GATE_WORDS = {
  HOLD: ['Backtest check: not supported', 'Backtest did not support these ideas, or had no evidence · advisory: holds nothing back'],
  ELIGIBLE: ['Backtest check: passed', 'When these ideas were recorded the backtest supported them.'],
  'N/A': ['No backtest check', 'The backtest check does not apply to these ideas.'],
  NONE: ['No backtest check recorded', 'No backtest check was recorded with these ideas.'],
};
export const gateWords = gate => GATE_WORDS[gate] || GATE_WORDS.NONE;
export const ruleName = rule => String(rule || 'not recorded').split('@')[0];

/** One scored cell (family x rule x gate x split) in figures: sample, hit rate and its range, mean R after costs. */
export function cellFigures(cell, kind = 'LIVE') {
  const v = cellView(cell);
  const judged = cell.status !== 'INSUFFICIENT_SAMPLE';
  const mean = num(cell.expectancy_r?.mean);
  return {key: `${cell.family}|${cell.rule_version_id || cell.rule_version}|${cell.gate_verdict}|${cell.split}`, testId: cellTestId(cell, kind),
    split: splitWord(cell.split), gate: cell.gate_verdict || 'NONE', gateText: gateWords(cell.gate_verdict)[0], gateWhy: gateWords(cell.gate_verdict)[1], rule: ruleName(cell.rule_version),
    n: num(cell.n) ?? 0, min: num(cell.min_n), judged, sample: v.sample, result: v.result, interval: v.interval,
    hit: judged ? (num(cell.hit_rate) === null ? null : percentOf(cell.hit_rate)) : null, breakEven: (num(cell.break_even_after_costs) === null ? null : percentOf(cell.break_even_after_costs)), noSkill: (num(cell.no_skill_rate) === null ? null : percentOf(cell.no_skill_rate)),
    r: mean === null ? null : rFormat.rText(mean), tone: toneOf(mean), note: cell.note || null};
}

/**
 * T-4055 (live 19 Nov 2026: three lines 'Tuning period -0.13 R', 'Tuning period +0.01 R', 'Tuning period +0.09 R' on one idea type):
 * a judged cell is named by its split; two cells with the same split are told apart by what differs between them, the backtest
 * check first, then the rule version. -> [{cell, label}] in the order given. Pure.
 */
export function judgedLabels(cells) {
  return cells.map(c => {
    const same = cells.filter(o => o.split === c.split);
    if (same.length < 2) return {cell: c, label: c.split};
    const by = field => new Set(same.map(o => o[field])).size > 1;
    const more = by('gateText') ? c.gateText : by('rule') ? c.rule : '';
    return {cell: c, label: more ? `${c.split} · ${more}` : c.split};
  });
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
    return {key: family, title: family === 'UNKNOWN' ? 'Unlabelled idea type' : familyName(family), cells, judged,
      n: cells.reduce((s, c) => s + c.n, 0), min: cells.find(c => c.min !== null)?.min ?? null,
      judgedText: `${judged.length} of ${cells.length} judgeable`};
  }).sort((a, b) => (b.judged.length > 0) - (a.judged.length > 0) || b.n - a.n || a.title.localeCompare(b.title));
}
