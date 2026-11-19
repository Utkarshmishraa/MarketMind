// T-3273 (owner 8 Nov 2026, Backtest rebuild): the words and numbers of the Backtest page from its one prepared read
// per tab (GET /api/ideas/backtest/view/<tab>, core/ideas/backtest_view.py). Pure: no fetch, no clock of its own;
// every grade, figure and state is the server's. Labels and numbers on the face, one status word; a sentence only in
// a row's "?" or its detail. A part the server could not read is said so, with its reason, never shown as empty.
import {backtestStatus} from '@/lib/ui-core/backtest-status';
import {fixed, percentOf, sentenceMoney} from '@/lib/ui-core/money.js';
import {durationText} from '@/lib/ui-core/age.js';
import {istClock, istDate, istDateWeekday} from '@/lib/ist-format';
import {registerView} from '@/lib/strategy-register';
import {familyName} from './model';
import {GRADE_BADGE} from './my-strategy-model';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => (num(n) === null ? '—' : fixed(n, 0));
const GRADE_RANK = {PROVEN: 0, 'SMALL EDGE': 1, 'NO EDGE': 2};
const PART_NAMES = {backtest: 'Nightly backtest', research: 'Research rules', register: 'Rules and live results',
  curves: 'Equity curves', my_strategies: 'My strategies'};

/** The grade badge {word, tone} of a server grade; an ungraded row is "Not tested". */
export const gradeBadge = g => GRADE_BADGE[g] || {word: 'Not tested', tone: 'mute'};

/** Tonight's run in one line: {word, tone, text, title}. The backtest's freshness is the one shared wording. */
export function runLine(run, now = Date.now()) {
  const bt = run?.backtest || {}, rr = run?.research || {};
  if (!run) return {word: 'Loading', tone: 'mute', text: '', title: ''};
  const status = backtestStatus(bt.state === 'UNAVAILABLE' && !bt.freshness ? null : bt.freshness, {now, olderRules: bt.state === 'OLDER_VERSION'});
  // UI spec RR8 (16 Nov: "Rebuilding" chip; "Backtest 16 Nov 06:07 · Research rules 13 Nov (116 wait for the next night)"):
  // "Results are being rebuilt (started 06:07) · rules last run Fri 13 Nov (116 run next night)"
  // T-4216 (live 19 Nov: "Results are being rebuilt" while no rebuild ran; a deploy no longer starts one): "being rebuilt"
  // only while the server says a rebuild runs; results built for older rules are said to be the previous build's
  const rebuilding = Boolean(bt.rebuilding) || (status.kind === 'rules' && Boolean(bt.freshness?.rules?.rebuild));
  const older = !rebuilding && status.kind === 'rules';
  const builtAt = `${istDateWeekday(bt.finished_at)} ${istClock(bt.finished_at)}`;
  const backtest = !bt.finished_at ? 'Backtest not run'
    : rebuilding ? `Results are being rebuilt (last built ${builtAt})`
      : older ? `Results are from the previous build, built ${builtAt}`
        : `Backtest ${builtAt}`;
  // T-3958 ('rules last run Tue 17 Nov' here, 'Last run Mon 16 Nov' on the Research rules card): one day for the run,
  // the session it covers (the card's); the time it was built only where the read names no session
  const ruleDay = rr.session ? istDateWeekday(`${rr.session}T12:00:00+05:30`) || rr.session : rr.built_at ? istDateWeekday(rr.built_at) : '';
  const research = rr.state === 'OK' ? `rules last run ${ruleDay || 'day not known'}` : 'research rules could not be read';
  const problems = [rr.failed ? `${rr.failed} failed` : '', rr.waiting ? `${rr.waiting} run next night` : ''].filter(Boolean).join(', ');
  const bad = status.kind === 'unavailable' || rr.state !== 'OK' || rr.failed;
  const word = bad ? 'Check' : status.kind === 'current' && !bt.rebuilding ? 'Done' : rebuilding ? 'Being rebuilt' : older ? 'Previous build' : 'Not current';
  return {word, tone: word === 'Done' ? 'ok' : 'act', text: [backtest, `${research}${problems ? ` (${problems})` : ''}`].join(' · '),
    title: [status.text, rr.state !== 'OK' ? rr.reason : ''].filter(Boolean).join('. ')};
}

const retryWords = p => (num(p.retry_in_s) === null ? '' : `; tried again in ${durationText(p.retry_in_s)}`);
const PART_WORDS = {
  UNAVAILABLE: p => `could not be read (${p.reason || 'no reason given'}${retryWords(p)})`,
  STALE: p => `last good build${num(p.age_s) === null ? '' : `, ${durationText(p.age_s)} old`}; the newer build failed (${p.reason || 'no reason given'}${retryWords(p)})`,
  RETRYING: p => `trying again now${num(p.age_s) === null ? '' : ` (showing the last good build, ${durationText(p.age_s)} old)`}`,
};

/** T-3545: every part that is not current, in plain words: [{key, label, state, text, reason}]. UNAVAILABLE "could not
 *  be read" with the reason and when it is tried again; STALE the last good build with its age; RETRYING "trying again". */
export function partNotes(parts) {
  return Object.entries(parts || {}).filter(([, p]) => p && PART_WORDS[p.state])
    .map(([key, p]) => ({key, label: PART_NAMES[key] || key, state: p.state, text: PART_WORDS[p.state](p), reason: p.reason || ''}));
}

/** One table row per family and side (long run, then recent only), then the families with no backtest: grade first,
 *  then the after-cost result per trade (best first). */
export function familyRows(families, runFinished = null) {
  if (!families || !Array.isArray(families.rows)) return [];
  const rows = families.rows.map(r => {
    const net = num(r.expectancy_rs);
    const grade = r.grade || {};
    return {key: r.key, family: r.family, side: r.side, name: `${familyName(r.family)} · ${r.side}`, kind: r.kind,
      grade: grade.grade || null, badge: gradeBadge(grade.grade), why: grade.basis || '', missing: grade.missing || [],
      // T-3547: the layer whose holdout earned the grade, and whether the row's figures include modelled (estimate) trades
      earned: grade.layer ? {layer: grade.layer, text: `certified on the ${grade.layer_words || 'recorded'} holdout`} : null,
      estimate: (num(r.modelled_trades) ?? 0) > 0 || r.upper_bound?.state === 'UPPER_BOUND',
      trades: count(r.trades), win: num(r.t1_rate) === null ? '—' : percentOf(r.t1_rate), net,
      result: net === null ? '—' : sentenceMoney(net, {sign: true}), tone: net === null ? 'none' : net > 0 ? 'gain' : net < 0 ? 'loss' : 'none',
      lastRun: (runFinished && istDateWeekday(runFinished)) || '—', raw: r};
  }).sort((a, b) => (GRADE_RANK[a.grade] ?? 3) - (GRADE_RANK[b.grade] ?? 3) || (b.net ?? -Infinity) - (a.net ?? -Infinity) || a.name.localeCompare(b.name));
  const untested = (families.untested || []).map(f => ({key: `${f.family}-untested`, family: f.family, side: null, name: familyName(f.family),
    kind: 'UNTESTED', grade: null, badge: gradeBadge(null), why: f.test_status?.why || '', missing: [], earned: null, estimate: false, trades: '—', win: '—', net: null,
    result: '—', tone: 'none', lastRun: '—', raw: {register: f}}));
  return [...rows, ...untested];
}

/** The equity curve of one row: cumulative after-cost rupees by month, with its words. */
export function curveOf(curve, state) {
  if (!Array.isArray(curve) || !curve.length) {
    return {points: [], text: state === 'BUILDING' ? 'Being built' : state === 'RETRYING' ? 'Trying again' : state === 'UNAVAILABLE' ? 'Could not be read' : 'No trades'};
  }
  let total = 0;
  const points = curve.map(m => (total += num(m.net_rupees) ?? 0));
  const trades = curve.reduce((n, m) => n + (num(m.trades) ?? 0), 0);
  return {points, text: `${sentenceMoney(total, {sign: true})} over ${count(trades)} trades, ${curve[0].month} to ${curve[curve.length - 1].month}`,
    total};
}

/** The paper (live) record of a register row beside the backtest: [{key, label, backtest, live}] rows. */
export function gapRows(row) {
  const reg = row.raw?.register;
  const cell = reg?.live?.headline || (reg?.live?.cells || [])[0] || null;
  const liveWin = cell && num(cell.hit_rate) !== null ? percentOf(cell.hit_rate) : null;
  const liveR = cell && num(cell.expectancy_r) !== null ? `${cell.expectancy_r >= 0 ? '+' : ''}${cell.expectancy_r.toFixed(2)} R` : null;
  const n = cell ? num(cell.n) : null;
  return [
    {key: 'trades', label: 'Trades', backtest: row.trades, live: n === null ? '—' : count(n)},
    {key: 'win', label: 'Hit target 1', backtest: row.win, live: liveWin || (n !== null ? `needs ${count(cell.min_n)}` : '—')},
    {key: 'result', label: 'A trade after costs', backtest: row.result, live: liveR || '—'},
  ];
}

/** The register row of a family for its rules and go-live (lib/strategy-register.ts registerView), or null. */
export function registerRowOf(row) {
  const reg = row.raw?.register;
  return reg ? registerView({families: [reg]}).rows[0] || null : null;
}

/** The families tab's face figures: graded counts (Proven, Small edge, No edge yet). */
export function gradeCounts(rows) {
  const by = g => rows.filter(r => r.grade === g).length;
  return [{key: 'proven', label: 'Proven', value: String(by('PROVEN'))}, {key: 'edge', label: 'Small edge', value: String(by('SMALL EDGE'))},
    {key: 'none', label: 'No edge', value: String(by('NO EDGE'))}, {key: 'untested', label: 'Not tested', value: String(rows.filter(r => !r.grade).length)}];
}
