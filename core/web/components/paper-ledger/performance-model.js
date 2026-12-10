// T-2642 (owner mandate Part 4.3 + 6): Research › Paper "Performance" section, formatting only. Every figure comes from
// GET /api/ideas/performance, /performance/summary and /performance/records (ideas/performance.py,
// ideas/outcome_records.py); nothing here computes a rate, an interval or a result. Paper live, replay and the modelled
// backtest stay in their own blocks. A record opens on Charts through the existing alert -> chart link (desk-review
// momentHref), never a second link builder.
import {ideasBaseUrl} from '../../lib/backend-transport';
import rFormat from '../../lib/r-format.js';
import deskReview from '../../lib/desk-logic/desk-review.js';
import {percentOf, sentenceMoney} from '../../lib/ui-core/money.js';
import {provenanceLabel} from '../../lib/ui-core/provenance.js';   // T-2642 Part 8: the one vocabulary
import {plainLabel} from '../../lib/ui-core/plain-words.js';
import {familyName} from '../../lib/plain-words';
import {istDateWeekday} from '../../lib/ist-format.js';

async function readJson(fetcher, path) {
  const response = await fetcher(`${ideasBaseUrl()}${path}`, {method: 'GET', cache: 'no-store'});
  const data = await response.json();
  if (!response.ok) throw new Error(data.detail || data.reason || `Performance HTTP ${response.status}`);
  return data;
}

export const fetchPerformance = (fetcher = fetch) => readJson(fetcher, '/api/ideas/performance');
export const fetchResearchSummary = (fetcher = fetch, kind = 'daily') =>
  readJson(fetcher, `/api/ideas/performance/summary?kind=${kind === 'weekly' ? 'weekly' : 'daily'}`);
export function fetchOutcomeRecords(fetcher = fetch, params = {}) {
  const q = new URLSearchParams();
  Object.entries(params || {}).forEach(([k, v]) => { if (v !== null && v !== undefined && v !== '') q.set(k, String(v)); });
  q.set('limit', '100');
  return readJson(fetcher, `/api/ideas/performance/records?${q}`);
}

const finite = v => typeof v === 'number' && Number.isFinite(v);
const words = v => String(v || '').replaceAll('_', ' ').toLowerCase();
export const toneOf = v => (!finite(v) || v === 0 ? 'none' : v > 0 ? 'gain' : 'loss');

/** One matrix row as the card shows it (the server's figures, in words). */
export function rowView(row = {}) {
  const judged = row.status === 'OK';
  const rate = finite(row.win_rate) ? percentOf(row.win_rate) : null;   // the shared percent format
  const be = finite(row.break_even_win_rate) ? percentOf(row.break_even_win_rate) : null;
  return {
    closed: row.closed ?? 0, signals: row.signals ?? 0, triggered: row.triggered ?? 0,
    counts: `${row.signals ?? 0} signals · ${row.triggered ?? 0} triggered · ${row.closed ?? 0} closed (${row.wins ?? 0} won, ${row.losses ?? 0} lost)`,
    result: judged && finite(row.expectancy_r) ? `${rFormat.rText(row.expectancy_r)} per idea after costs` : (row.sample || 'too few to judge'),
    // the card face (T-2532 glance rows: a few words); the sentences above are the row's tooltip and drawer
    face: judged && finite(row.expectancy_r) ? `${rFormat.rText(row.expectancy_r)} each` : 'too few to judge',
    faceRate: judged && rate ? `${rate} won` : `${row.wins ?? 0} won, ${row.losses ?? 0} lost`,
    range: judged && Array.isArray(row.expectancy_r_ci) ? `likely ${rFormat.rText(row.expectancy_r_ci[0])} to ${rFormat.rText(row.expectancy_r_ci[1])}` : null,
    winRate: judged && rate ? `${rate} won${be ? ` · break-even ${be}` : ''}` : null,
    extra: judged ? [finite(row.profit_factor) ? `profit factor ${row.profit_factor}` : null,
      finite(row.max_drawdown_r) ? `worst run ${rFormat.rText(-row.max_drawdown_r)}` : null,
      finite(row.max_drawdown_session_r) ? `worst days ${rFormat.rText(-row.max_drawdown_session_r)}` : null,
      finite(row.cost_r_sum) ? `costs ${rFormat.rText(-row.cost_r_sum)} in all` : null].filter(Boolean).join(' · ') : null,
    total: finite(row.net_r_sum) ? `${rFormat.rText(row.net_r_sum)} in all` : null,
    last: row.last_evaluated || null,
    tone: judged ? toneOf(row.expectancy_r) : 'none',
    judged,
  };
}

/** T-3963 (live 19 Nov 2026: 'staged breakout · buy · option', three keys in lower case): an idea type in a trader's
 *  words: the family by the ONE display-name map, then what was done ('Staged breakout · options bought'). */
const KIND_WORDS = {OPTION: 'options', EQUITY: 'shares', FUTURE: 'futures'};
const SIDE_DONE = {BUY: 'bought', SELL: 'sold'};
export function typeTitle(r = {}) {
  const kind = KIND_WORDS[String(r.kind || '').toUpperCase()] || words(r.kind);
  const done = SIDE_DONE[String(r.side || '').toUpperCase()] || words(r.side);
  return `${familyName(r.family) || 'Idea type not recorded'} · ${kind ? [kind, done].filter(Boolean).join(' ') : `segment not recorded${done ? `, ${done}` : ''}`}`;
}

/** The idea-type rows of the paper live block, judged first, each with the filter of its outcome records. */
export function typeRows(view) {
  const rows = view?.blocks?.PAPER_LIVE?.by_type || [];
  return rows.map(r => ({key: `${r.family}|${r.side}|${r.kind}`, title: typeTitle(r),
    params: {family: r.family, side: r.side, kind: r.kind}, ...rowView(r),
    regimes: Object.entries(r.by_regime || {}).map(([name, b]) => `${words(name)}: ${b.closed} closed${finite(b.expectancy_r) ? `, ${rFormat.rText(b.expectancy_r)}` : ''}`)}))
    .sort((a, b) => Number(b.judged) - Number(a.judged) || b.closed - a.closed);
}

// T-3406 (review 12 Nov: 'group derivatives', 'loss filter cost share' on the card): each check the outcome records
// stamp (ideas/outcome_records.py confirmations) in a trader's words; the code stays the row's key and filter
const CHECK_NAMES = {
  backtest_gate: 'Backtest check passed',
  market_now: 'Market moving the same way',
  intraday_regime: "Today's market type agrees",
  'loss_filter:market_agrees': 'Market agrees (loss filter)',
  'loss_filter:cost_share': 'Costs a small share (loss filter)',
  'loss_filter:late_cutoff': 'Not too late in the day (loss filter)',
  'group:direction': 'Direction indicators agree',
  'group:volatility': 'Volatility agrees',
  'group:derivatives': 'Options data agrees',
  'group:execution': 'Good spread and liquidity',
  // the groups before the 12 Nov merge into Direction (older records keep them)
  'group:price_structure': 'Price structure agrees',
  'group:trend': 'Trend indicators agree',
  'group:momentum': 'Momentum agrees',
  'group:participation': 'Volume and breadth agree',
};
/** One check code in words (an unlisted one through the shared plain-words map, never the raw code). */
export const checkName = code => CHECK_NAMES[code] || plainLabel(String(code || '').replace(/^(group|loss_filter):/, ''));

const noPass = r => r.passed?.n === 0 && r.failed?.n > 0;
export const NO_PASS_WORDS = 'No closed idea passed this check, so it cannot tell good ideas from bad ones yet.';
/** The backtest check is a label, never a block (decision D-013), so its row says what that means for alerts. */
export const NO_BACKTEST_PASS_WORDS = 'No closed idea came from a type the nightly backtest passed. It is a warning label only: alerts are still sent.';

/** What each confirmation adds over the base trigger (all idea types together), from the server's comparison. */
export function confirmationRows(view) {
  const rows = (view?.blocks?.PAPER_LIVE?.incremental || []).filter(r => r.family === 'ALL');
  return rows.map(r => ({key: r.confirmation, title: checkName(r.confirmation),
    params: {confirmation: r.confirmation, result: 'passed'},
    base: `${r.base.n} closed${finite(r.base.mean_net_r) ? `, ${rFormat.rText(r.base.mean_net_r)} each` : ''}`,
    passed: `passed ${r.passed.n}${finite(r.passed.mean_net_r) ? `, ${rFormat.rText(r.passed.mean_net_r)} each` : ''}`,
    failed: `failed ${r.failed.n}${finite(r.failed.mean_net_r) ? `, ${rFormat.rText(r.failed.mean_net_r)} each` : ''}`,
    // T-4293 (live review 20 Nov 2026: '0 passed · 1092 failed' with no meaning): a check no idea passed cannot tell good from bad ideas
    change: finite(r.delta_mean_net_r) ? `${rFormat.rText(r.delta_mean_net_r)} from keeping only the passed ones` : noPass(r) ? (r.confirmation === 'backtest_gate' ? NO_BACKTEST_PASS_WORDS : NO_PASS_WORDS) : (r.passed.sample || 'too few to judge'),
    face: finite(r.delta_mean_net_r) ? `${rFormat.rText(r.delta_mean_net_r)} each` : noPass(r) ? (r.confirmation === 'backtest_gate' ? 'none passed · alerts still sent' : 'none passed') : 'too few to judge',
    faceCounts: `${r.passed.n} passed · ${r.failed.n} failed`,
    tone: toneOf(r.delta_mean_net_r)}));
}

/** One line per other provenance (never mixed with the paper rows). */
export function otherBlocks(view) {
  const replay = view?.blocks?.REPLAY;
  const bt = view?.blocks?.MODELLED_BACKTEST;
  return [
    {key: 'replay', label: provenanceLabel('REPLAY', 'paper'), text: replay?.overall ? `${rowView(replay.overall).counts} · ${rowView(replay.overall).result}` : (replay?.reason || 'No replay run stored')},
    {key: 'backtest', label: provenanceLabel('MODELLED_BACKTEST', 'paper'), text: bt?.status === 'OK' ? `${bt.families.length} idea types in the nightly backtest · net ₹ per modelled trade` : (bt?.reason || 'Backtest figures unavailable')},
  ];
}

/** The research summary in plain lines (every number from the server). */
export function summaryLines(s) {
  if (!s || s.status !== 'OK') return {title: null, lines: [], face: [], empty: s?.reason ? 'No summary yet' : 'No research summary yet', why: s?.reason || null};
  const stages = Object.entries(s.counts_by_stage || {}).filter(([, n]) => n > 0).map(([k, n]) => `${words(k)} ${n}`);
  const lines = [
    {key: 'stages', head: 'By stage', text: stages.join(' · ') || 'no ideas'},
    {key: 'types', head: 'Best paper idea types across all sessions', text: (s.top_types || []).map(t => `${words(t.family)} ${words(t.side)} ${rFormat.rText(t.expectancy_r)}`).join(' · ') || s.top_types_note || 'none judged yet'},
    {key: 'failures', head: 'Top failure reasons', text: (s.top_failures || []).map(f => `${f.plain} (${f.count})`).join(' · ') || 'none'},
    {key: 'regimes', head: 'Losses by market type', text: Object.entries(s.regime_failures || {}).map(([k, v]) => `${words(k)} ${v.losses}`).join(' · ') || 'none'},
    {key: 'drift', head: 'Paper vs backtest', text: (s.drift || []).filter(d => finite(d.drift_rupees)).map(d => `${words(d.family)} ${words(d.side)} ${sentenceMoney(d.drift_rupees, {sign: true})}`).join(' · ') || 'too few paper ideas to compare'},
    {key: 'better', head: 'Improved', text: (s.changes?.improved || []).map(c => `${words(c.type)} ${rFormat.rText(c.change_r)}`).join(' · ') || 'none'},
    {key: 'worse', head: 'Deteriorated', text: (s.changes?.deteriorated || []).map(c => `${words(c.type)} ${rFormat.rText(c.change_r)}`).join(' · ') || 'none'},
  ];
  const top = (s.top_failures || [])[0];
  const face = [{key: 'ideas', text: `${s.ideas ?? 0} outcome records · ${s.overall?.closed ?? 0} paper closes`},
    {key: 'reason', text: top ? `top reason: ${words(top.code)}` : 'no failure reason'}];
  // UI spec RP7 (16 Nov: "Session 2026-11-13"): the session as a day ("Fri 13 Nov"); a week keeps its own label
  const day = s.kind === 'weekly' ? '' : istDateWeekday(/^\d{4}-\d{2}-\d{2}$/.test(String(s.period || '')) ? `${s.period}T12:00:00+05:30` : '');
  return {title: s.kind === 'weekly' ? `Week ${s.period}` : `Session ${day || s.period}`, lines, face, empty: null, why: null};
}

/** The outcome records of one row, each with its chart link (the existing alert -> chart route). */
export function recordItems(body) {
  return (body?.items || []).map(r => ({key: r.idea_id, title: r.tradingsymbol || r.symbol || r.idea_id,
    state: words(r.state), when: r.signal_at, result: finite(r.net_r) ? rFormat.rText(r.net_r) : null, tone: toneOf(r.net_r),
    reasons: (r.failures || []).map(words).join(', '), provenance: provenanceLabel(r.provenance, 'paper'),
    chartHref: r.chart ? deskReview.momentHref(r.chart) : null}));
}
