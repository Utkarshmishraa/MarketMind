// T-4333 stage 1 (owner 21 Nov 2026: "show what is working on our strategies pages first, then the other scenarios"): the words and figures of
// Research › Results' "What works so far" card from GET /api/ideas/backtest/view/works (core/ideas/backtest_works.py). MAPPING ONLY: every
// figure, tier, grade and count is the server's; this file formats them. RESEARCH / PAPER / SIMULATED, not certified: no row is an idea,
// an alert or an order. Unknown stays a dash, never 0.
import {fixed, percentOf, sentenceMoney, signedNumber} from '@/lib/ui-core/money.js';
import {familyName, withoutCodes} from '@/lib/plain-words';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => (num(n) === null ? '—' : n.toLocaleString('en-IN'));
const MARKETS = [[/\bTREND_UP\b/g, 'market trending up'], [/\bTREND_DOWN\b/g, 'market trending down'], [/\bRANGE\b/g, 'sideways market']];
const results = n => `${count(n)} result${n === 1 ? '' : 's'}`;
// a family key or a My strategy register name that a server label carries ('TRIAL_NIFTY_ORB60 PE', 'Retune (live My strategy dema-10-20-15-breakdown)')
const FAMILY_KEY = /\bTRIAL_[A-Z0-9_]+/g;
const STRATEGY_SLUG = /\((?:live|research-status) My strategy ([a-z0-9-]+)(?:, ([a-z]+))?\)/g;
const slugWords = (slug, tail) => `(My strategy ${slug.replace(/^owner-/, '').replace(/-/g, ' ')}${tail ? `, ${tail}` : ''})`;
/** Server words for a screen: ticket ids, family keys, register slugs and search jargon said plainly (one place for the whole Research results card). */
export const plainServed = text => withoutCodes(String(text ?? '')
  .replace(FAMILY_KEY, m => familyName(m)).replace(STRATEGY_SLUG, (_, slug, tail) => slugWords(slug, tail))
  .replace(/\bHolm \/ BH\b/g, 'the multiple-testing checks'));
/** A line's label in plain words (the library names market types in capitals). */
export const plainLine = line => plainServed(MARKETS.reduce((s, [re, w]) => s.replace(re, w), String(line || ''))).replace(/\bsignal\b/i, '').replace(/^[\s·]+|[\s·]+$/g, '');

export const GRADE_TONE = {PROVEN: 'ok', 'SMALL EDGE': 'watch', 'NO EDGE': 'mute'};
// the one library word "No edge" split into what it means (the server's `state`, display only: the grade itself is never changed)
export const STATE_TONE = {GRADED: 'ok', HELD_ONE: 'watch', HELD_MANY: 'watch', NO_NEIGHBOURS: 'watch', CHANCE: 'mute', LOSES: 'mute', TOO_FEW: 'mute',
  NOT_SCORED: 'mute', NOT_JUDGED: 'mute'};
export const GRADE_WORD = {PROVEN: 'Proven', 'SMALL EDGE': 'Small edge', 'NO EDGE': 'No edge yet'};
const CONFIRM_WORDS = {POSITIVE: 'Confirmed positive', NEGATIVE: 'Confirming record is negative', WAITING: 'Waiting for 30 results', NONE: 'No forward record yet'};
const CORRECTION_WORDS = {PASSES: 'Passes', FAILS: 'Does not pass', NOT_RUN: 'Not run for this type'};
export const FACE = ['rank', 'name', 'net', 'confirm', 'grade'];
export const TIER_ORDER = ['PASSES', 'CORRECTED', 'PROMISING', 'DEV_ONLY'];   // the "what works" groups; the rest are the other scenarios

function netText(r) {
  const d = r.development || {};
  if (num(d.mean_net_rupees) !== null) return `${sentenceMoney(d.mean_net_rupees, {sign: true})} a trade`;
  if (num(d.mean_net_pct) !== null) return `${signedNumber(d.mean_net_pct, 3, ' %')} a trade`;
  return '—';
}

function riskFacts(r) {
  const k = r.risk || {};
  if (k.state !== 'OK') return {avgR: '—', r2: '—', kelly: '—', loss: '—', drawdown: '—', ruin: '—', doubling: '—', unit: ''};
  const block = k.monte_carlo?.block || {};
  const dbl = k.doubling || {};
  const kelly = k.kelly || {};
  const unit = k.unit === 'R' ? 'R (its own stop)' : k.unit === 'average loss' ? 'units of its average loss (no stop kept)' : String(k.unit || '');
  return {
    unit, avgR: num(k.mean_r) === null ? '—' : `${signedNumber(k.mean_r, 2)} (${unit})`,
    r2: num(k.r2_cumulative_r) === null ? '—' : `${fixed(k.r2_cumulative_r, 2)} cumulative result vs trade count${num(k.r2_equity) === null ? '' : `; ${fixed(k.r2_equity, 2)} equity curve vs time`}`,
    kelly: num(kelly.full) === null ? '—'
      : `full ${percentOf(kelly.full)}, half ${percentOf(kelly.half)}, quarter ${percentOf(kelly.quarter)} of equity per unit risked; likely range ${percentOf(kelly.p05)} to ${percentOf(kelly.p95)}${kelly.overbet_risk ? '; a noisy edge, full Kelly overbets' : ''}`,
    loss: num(block.p_loss) === null ? '—' : `${percentOf(block.p_loss, 1)} chance of a loss over ${count(block.trades)} trades`,
    drawdown: num(block.max_drawdown?.p95) === null ? '—' : `${percentOf(block.max_drawdown.p95, 1)} worst fall (1 in 20), ${count(block.paths)} simulated paths`,
    ruin: num(block.p_ruin) === null ? '—' : `${percentOf(block.p_ruin, 1)} chance of losing half the capital`,
    doubling: num(dbl.doubling_after_loss?.p_drawdown_over_half) === null ? '—'
      : `doubling after a loss: ${percentOf(dbl.doubling_after_loss.p_drawdown_over_half, 0)} chance of a half-capital fall against ${percentOf(dbl.fixed.p_drawdown_over_half, 0)} with fixed risk (shown only to measure its ruin)`,
  };
}

function rowOf(r) {
  const d = r.development || {}, c = r.confirmation || {}, corr = r.correction || {}, later = d.later_window || {};
  const grade = r.grade || null;
  const name = r.kind === 'LIVE_FAMILY' ? `${familyName(r.family) || r.name} · ${r.side}` : plainServed(r.name);
  const confirmN = c.n ? ` (${results(c.n)}${num(c.mean_net_rupees ?? c.mean_net_pct) === null ? '' : `, ${c.mean_net_rupees != null ? sentenceMoney(c.mean_net_rupees, {sign: true}) : signedNumber(c.mean_net_pct, 2, ' %')} a trade`})` : '';
  return {
    key: r.key, rank: r.rank, name, line: plainLine(r.line), kind: r.kind, tier: r.tier,
    where: [r.universe, r.frame, r.vehicle].filter(Boolean).join(' · '), side: r.side || '',
    net: netText(r), netTone: (num(d.mean_net_rupees ?? d.mean_net_pct) ?? 0) > 0 ? 'gain' : (num(d.mean_net_rupees ?? d.mean_net_pct) ?? 0) < 0 ? 'loss' : 'none',
    trades: count(d.n), win: num(d.win_pct) === null ? '—' : `${fixed(d.win_pct, 0)} %`, t: num(d.t) === null ? '—' : fixed(d.t, 1),
    later: num(later.mean) === null && num(later.mean_net_rupees) === null ? '—' : `${num(later.mean) !== null ? signedNumber(later.mean, 3, ' %') : sentenceMoney(later.mean_net_rupees, {sign: true})} a trade over ${count(later.days ?? later.n)} ${later.days != null ? 'days' : 'trades'}`,
    confirm: `${CONFIRM_WORDS[c.state] || '—'}${confirmN}`, confirmState: c.state,
    correction: corr.state === 'PASSES' ? 'Passes' : corr.state === 'FAILS' ? `${CORRECTION_WORDS.FAILS}${corr.words ? ` (${corr.words})` : ''}` : CORRECTION_WORDS[corr.state] || '—',
    grade: r.state?.words || (grade ? (GRADE_WORD[grade] || grade) : 'Not graded'), tone: STATE_TONE[r.state?.code] || GRADE_TONE[grade] || 'mute',
    libraryGrade: grade ? (GRADE_WORD[grade] || grade) : 'Not graded',
    gradeWhy: (r.grade_reasons || []).join('; '), trials: num(r.trials) === null ? '' : `${count(r.trials)} tries counted by the repo`,
    risk: riskFacts(r), search: `${name} ${r.name || ''} ${r.line || ''}${r.universe || ''}`.toLowerCase(), raw: r,
  };
}

/** -> {state: 'loading'} | {state: 'na', reason} | {state: 'ok', label, headline, lines, used, groups: [{code, words, rows}], other, counts}. */
export function worksModel(read) {
  const part = read?.parts?.works;
  const w = read?.works;
  if (!read) return {state: 'loading'};
  if (!w) return part?.state === 'BUILDING' ? {state: 'building'} : {state: 'na', reason: part?.reason || 'the list could not be built'};
  if (w.state !== 'OK') return {state: 'na', reason: Object.values(w.sources || {}).map(s => s.reason).filter(Boolean).join('; ') || 'nothing is stored yet'};
  const c = w.counts || {};
  const rows = (w.rows || []).map(rowOf);
  const words = Object.fromEntries((w.tiers || []).map(t => [t.code, t.words]));
  const groups = TIER_ORDER.map(code => ({code, words: words[code] || code, rows: rows.filter(r => r.tier === code)})).filter(g => g.rows.length);
  const other = rows.filter(r => !TIER_ORDER.includes(r.tier));
  const nothing = !c.passes_correction_and_confirmed;
  const lines = [
    `${count(c.results)} results tested after costs (${count(c.rules)} rules and idea types).`,
    `${count(c.positive_in_development)} are positive in development; ${count(c.positive_with_t_2_or_more)} of those are clearly above chance.`,
    `${count(c.confirmed_positive)} confirmed positive on a later record of 30 or more results; ${count(c.passes_correction)} pass the multiple-testing correction.`,
    nothing ? 'None passes every check yet.' : `${count(c.passes_correction_and_confirmed)} pass every check.`,
  ];
  const used = (w.used || []).map(u => ({key: u.key, name: `${familyName(String(u.key).split('|')[0]) || u.key} · ${String(u.key).split('|')[1]}`, verdict: u.verdict,
    detail: `${count(u.n)} trades, ${num(u.mean_net_rupees) === null ? '—' : `${sentenceMoney(u.mean_net_rupees, {sign: true})} a trade`}${num(u.mean_r) === null ? '' : `, ${signedNumber(u.mean_r, 2)} R`}; `
      + `${CONFIRM_WORDS[u.confirmation] || ''}${u.confirmation_n ? ` (${results(u.confirmation_n)})` : ''}`,
    tone: num(u.mean_net_rupees) === null ? 'none' : u.mean_net_rupees > 0 ? 'gain' : 'loss', grade: u.state?.words || (u.grade ? (GRADE_WORD[u.grade] || u.grade) : 'Not graded')}));
  return {state: 'ok', label: w.label, headline: lines[0], lines, used, groups, other, counts: c, basis: plainServed(w.risk_basis), note: plainServed(w.note), built: w.built_at, sources: w.sources || {},
    edge: edgeModel(w.edge_search)};
}

const REAL_WORDS = {n: n => `${count(n)} priced trade${n === 1 ? '' : 's'} on recorded prices`};

function realLine(r) {
  if (!r) return '';
  const net = r.net_per_lot || {};
  const lot = num(net.mean) === null ? '' : `, ${sentenceMoney(net.mean, {sign: true})} a lot after costs (95 % range ${sentenceMoney(net.lo, {sign: true})} to ${sentenceMoney(net.hi, {sign: true})})`;
  return `${REAL_WORDS.n(r.priced || 0)}${lot}${r.readable ? '' : '; too few to read'}`;
}

/** The edge search's one summary in the owner's order (the server's ``edge_search``): -> null while none is stored, else {headline, groups, lists}. */
export function edgeModel(es) {
  if (!es || !Array.isArray(es.groups)) return null;
  const c = es.counts || {};
  const groups = es.groups.map(g => ({code: g.code, title: g.title, count: g.count, items: (g.items || []).map(i => ({key: i.key, name: plainLine(i.name || i.key),
    conclusion: plainServed(i.conclusion), why: plainServed(i.why), real: realLine(i.real)}))}));
  const lists = [['notdone', 'Not done yet', es.not_done], ['forward', 'To forward paper trade from Monday', es.forward], ['weakest', 'The weakest assumptions', es.weakest],
    ['owner', 'What you decide', es.owner_decides], ['collector', 'What the collector should start recording', es.collector]]
    .filter(([, , rows]) => Array.isArray(rows) && rows.length).map(([code, title, rows]) => ({code, title, rows}));
  return {label: es.label, asOf: es.as_of || '', headline: `${count(c.on_the_list)} rules and idea types were run through the search.`, groups, lists, real: es.real_run || null};
}

/** The rows a search keeps (every typed word must be in the row's words). */
export function filterWorks(rows, query = '') {
  const words = String(query).toLowerCase().split(/\s+/).filter(Boolean);
  return words.length ? rows.filter(r => words.every(x => r.search.includes(x))) : rows;
}
