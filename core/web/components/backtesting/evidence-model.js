// The Backtest page's evidence facts for the Details drawer and a family's detail (T-3273: moved here with their tests
// from the old Idea types board, T-2432 / T-2870 / T-2871 / T-2872 / T-2874 / T-2997): closest to passing every test as a
// checklist, the last certification run's own figures, how much searching stands behind the figures, how long a family's
// trades are held, and the modelled-price upper bound. Pure: every figure and state is the server's (the families tab of
// GET /api/ideas/backtest/view); unknown stays unknown (never 0). Research on modelled replay trades; never advice.
import {familyName, moneyOrUnknown, shareOrUnknown} from './model';
import {provenanceLabel} from '@/lib/ui-core/provenance.js';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => Number(n || 0).toLocaleString('en-IN');
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "2026-10-21" -> "21 Oct" */
export const shortDay = d => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : null;
};

const CHECK_NUM = v => (Math.round(v * 100) / 100).toLocaleString('en-IN');
const STAGE = {
  DEVELOPMENT_FAIL: 'Still short on the first test (the development days)',
  PENDING_HOLDOUT_SAMPLE: 'Passed the first test; waiting for enough holdout trades',
  FAILED: 'Failed its one holdout test',
  REFUSED_SPENT_HOLDOUT: 'Its holdout days are already used',
  REFUSED_REPEAT: 'Its holdout was already judged',
};
// T-2642 Part 8: a cell's price evidence in the one vocabulary (REAL_OPTION / EQUITY: real past prices; MODELLED)
const evidenceOf = raw => provenanceLabel(raw || 'MODELLED', 'backtest');

/** One missed test in plain words: what it has, what passing needs, by how much it is short. */
export function checkText(c) {
  const have = num(c.have), need = num(c.need), short = num(c.short);
  if (c.kind === 'text' || have === null || need === null) return c.detail || 'cannot be measured yet';
  if (c.kind === 'rupees') return `${moneyOrUnknown(have)} per trade, needs ${moneyOrUnknown(need)} or more`;
  if (c.kind === 'share') return `${shareOrUnknown(have)}, needs ${shareOrUnknown(need)} or more`;
  if (c.kind === 'p') return `score ${CHECK_NUM(have)}, needs to beat ${CHECK_NUM(need)}`;
  return `${CHECK_NUM(have)} of ${CHECK_NUM(need)} needed${short !== null ? ` (${CHECK_NUM(short)} short)` : ''}`;
}

/**
 * T-2432 (owner 30 Oct): the "closest to certified" card from `closest_to_certified` of GET backtest/families: the cells
 * in the server's order (fewest failing checks, then smallest shortfall; no rule here), each with what it still misses.
 * Research on modelled replay trades, labelled PAPER-SIMULATED. Unknown stays unknown; never a recommendation.
 */
export function closestView(body, limit = 8) {
  const c = body?.closest_to_certified;
  if (!c) return {state: 'missing', rows: [], more: 0};
  if (c.state === 'UNAVAILABLE') return {state: 'na', reason: c.reason || 'no test result yet', rows: [], more: 0};
  const all = list(c.cells);
  const t = c.thresholds || {};
  return {
    state: all.length ? 'ok' : 'empty', rows: all.slice(0, limit).map(r => ({
      key: `${r.family}|${r.side}|${r.layer}`, rank: r.rank, title: `${familyName(r.family)} · ${r.side}`,
      evidence: evidenceOf(r.evidence), stage: STAGE[r.status] || 'Not passed yet',
      misses: `${r.failing} ${r.failing === 1 ? 'test' : 'tests'} to pass`,
      checks: list(r.checks).map(k => ({id: k.id, label: k.label, text: checkText(k)})),
    })), more: Math.max(0, all.length - limit),
    old: c.current === false ? 'This list comes from a test run for older rules.' : null,
    // why nothing is listed (server's plain words: e.g. every candidate is an idea type not yet backed by research)
    why: all.length ? null : (c.reason || null),
    bar: `Passing all tests needs ${t.trades ?? '?'} trades, ${t.sessions ?? '?'} trading days, a day-by-day t-score of ${t.t_stat ?? '?'}, `
      + `the false-discovery test at ${t.fdr_q ?? '?'} and ${t.holdout_trades ?? '?'} holdout trades.`,
    basis: c.basis || null,
  };
}


const sessionsWord = n => (n === 1 ? '1 session' : `${count(n)} sessions`);
/**
 * T-2977 (T-2874): how long one family's backtest trades are held, from the row's own `horizon` (config, the server's
 * words): `short` on the row, `text` in its card. A horizon the server could not read is said so (never a guess); an
 * answer from before T-2874 (no horizon) shows nothing.
 */
export function horizonText(h) {
  if (!h || typeof h !== 'object') return null;
  if (h.state !== 'OK') return {short: 'Hold not known', text: `How long trades are held is not known: ${h.reason || 'no reason given'}.`};
  const n = num(h.sessions);
  if (h.label === 'SAME_DAY_PLAN_EXIT') return {short: 'Same day', text: 'Held the same day: flat by the plan exit (15:15 on a regular session).'};
  if (h.idea_horizon === 'INTRADAY') return {short: 'Same day', text: 'Held the same session: an intraday cash short, flat by the square-off.'};
  if (n === null) return {short: 'Hold not stated', text: 'How long trades are held is not stated.'};
  const follow = num(h.follow_up?.sessions);
  return {short: `Up to ${sessionsWord(n)}`,
    text: `Held up to ${sessionsWord(n)}${follow === null ? '' : `; after a stop or the time limit a Short Term follow-up is held up to ${sessionsWord(follow)}`}.`};
}

/**
 * T-2977 (T-2872): how much searching stands behind the figures (the server's `study_evidence`): attempted trials
 * across every study, the newest year's trial budget, the holdouts already read. Warning only, never a gate. Glance rows;
 * null for an answer from before T-2872.
 */
export function studyEvidenceRows(body) {
  const e = body?.study_evidence;
  if (!e || typeof e !== 'object') return null;
  if (e.state !== 'OK') return [{key: 'na', label: 'Study record', value: 'Not available', level: 'watch',
    sentence: `The study record could not be read: ${e.reason || 'no reason given'}. Warning only, never a gate.`}];
  const rows = [{key: 'trials', label: 'Trials tried', value: count(e.attempted_trials),
    sentence: `${count(e.attempted_trials)} variants tried across every study and test run so far: the more tried, the more likely a good-looking one is luck. Warning only, never a gate.`}];
  const y = list(e.years).slice(-1)[0];   // the newest year tried (the server sorts them)
  if (y) {
    const over = num(y.over_budget_families) || 0;
    // T-3041 (live 6 Nov: "726 of 270"): trials are not a share of the plan, they can pass it; said as two facts
    const pastPlan = num(y.trials) !== null && num(y.budget) !== null && y.trials > y.budget;
    rows.push({key: 'budget', label: `Trial plan ${y.year}`, value: pastPlan ? `${count(y.trials)} tried; plan was ${count(y.budget)}` : `${count(y.trials)} of ${count(y.budget)} planned`, level: over || pastPlan ? 'watch' : undefined,
      sentence: `${y.year}: ${count(y.trials)} variants tried; the plan was at most ${count(y.budget)} for the ${count(y.families)} idea types tried${over ? `; ${count(over)} idea type${over === 1 ? ' is' : 's are'} past its share` : ''}. Warning only, never a gate.`});
  }
  const spent = num(e.holdouts_spent) || 0;
  rows.push({key: 'holdouts', label: 'Holdouts read', value: count(spent),
    sentence: `${count(spent)} holdout${spent === 1 ? '' : 's'} already read: each holdout is read once, so a study that read one needs fresh data next. Warning only, never a gate.`});
  return rows;
}

/** One check's have / need in figures (kind from the server: rupees, share, p, count, text). */
export function checkFigures(c) {
  const have = num(c.have), need = num(c.need);
  if (c.kind === 'text' || have === null || need === null) return {have: c.detail || 'not measured yet', need: ''};
  if (c.kind === 'rupees') return {have: moneyOrUnknown(have), need: `${moneyOrUnknown(need)}+`};
  if (c.kind === 'share') return {have: shareOrUnknown(have), need: `${shareOrUnknown(need)}+`};
  if (c.kind === 'p') return {have: CHECK_NUM(have), need: `beat ${CHECK_NUM(need)}`};
  return {have: CHECK_NUM(have), need: CHECK_NUM(need)};
}

/**
 * T-2432 as a checklist: the cells in the server's order (fewest failing tests first), each failing test with what it
 * has and what passing needs; `missing` names the tests still missing (T-2507: the card says it in one line, the
 * have / need table is the drawer's). `state`: missing (an answer from before T-2432: no card), na, empty, ok.
 */
export function certChecklist(body, limit = 3) {
  const v = closestView(body, limit);
  const raw = list(body?.closest_to_certified?.cells);
  return {
    state: v.state, reason: v.reason || null, old: v.old || null, more: v.more, bar: v.bar || null, basis: v.basis || null,
    rows: v.rows.map((r, i) => ({key: r.key, rank: r.rank, title: r.title, evidence: r.evidence, stage: r.stage,
      failing: raw[i]?.failing ?? r.checks.length, missing: list(raw[i]?.checks).map(c => c.label).join(', ') || 'not stated',
      checks: list(raw[i]?.checks).map(c => ({id: c.id, label: c.label, ...checkFigures(c)}))})),
  };
}

/**
 * T-2870 / T-2871 (live 5 Nov: no holdout sessions, cumulative trials, DSR or PBO on any Backtest view): the last
 * certification run's own figures (closest_to_certified.run, as certify.py wrote them; nothing computed here), one
 * glance row each: label, short value, its sentence. DSR and PBO are report-only checks: they never pass or fail a
 * test. null for an answer without them (before the server change, or no certification run).
 */
export function certifyRunView(body, istStamp = v => v) {
  const c = body?.closest_to_certified;
  const run = c?.run;
  if (!run || typeof run !== 'object') return null;
  const h = run.holdout || {};
  const span = h.from && h.to ? ` (${shortDay(h.from)} – ${shortDay(h.to)})` : '';
  const rows = [
    {key: 'holdout', label: 'Holdout', value: num(h.sessions) === null ? 'Not stated' : `${count(h.sessions)} sessions`,
      sentence: num(h.sessions) === null ? 'The run did not state its holdout sessions.'
        : `${count(h.sessions)} holdout sessions${span}: kept apart, each judged once.`},
    {key: 'trials', label: 'Trials so far', value: num(run.trials) === null ? 'Not stated' : count(run.trials),
      sentence: num(run.trials) === null ? 'The run did not state its trial count.'
        : `${count(run.trials)} trials counted across every run${num(run.run_trials) === null ? '' : ` (${count(run.run_trials)} in this run)`}${num(run.fdr_trials) === null ? '' : `; the false-discovery test covered ${count(run.fdr_trials)} cells`}.`},
  ];
  const dsr = run.dsr || {};
  rows.push(num(dsr.best) === null
    ? {key: 'dsr', label: 'Deflated Sharpe', value: 'Not measured', sentence: `Deflated Sharpe ratio not measured: ${dsr.reason || 'no reason given'}. Report only, never a test.`}
    : {key: 'dsr', label: 'Deflated Sharpe', value: dsr.best.toFixed(2),
      sentence: `Deflated Sharpe ratio, best of ${count(dsr.measured)} measured cells: ${dsr.best.toFixed(2)} (the chance the edge is real after the trials so far; near 1 is strong). Report only, never a test.`});
  const pbo = run.pbo || {};
  rows.push(pbo.state === 'OK' && num(pbo.pbo) !== null
    ? {key: 'pbo', label: 'Overfitting chance', value: shareOrUnknown(pbo.pbo),
      sentence: `Probability of backtest overfitting (PBO): ${shareOrUnknown(pbo.pbo)}${num(pbo.splits) === null ? '' : ` over ${count(pbo.splits)} splits`}${num(pbo.trials) === null ? '' : ` of ${count(pbo.trials)} trials`} (lower is better). Report only, never a test.`}
    : {key: 'pbo', label: 'Overfitting chance', value: 'Not measured', sentence: `Probability of backtest overfitting (PBO) not measured: ${pbo.reason || 'no reason given'}. Report only, never a test.`});
  return {rows, when: c.generated_at ? `Last certification run ${istStamp(c.generated_at)}` : 'Last certification run: time not stated',
    old: c.current === false ? 'From a certification run for older rules.' : null};
}

/** T-2997: the server's upper-bound words of a row built from MODELLED option prices; null for a real-price row. */
export const boundText = f => (f && f.upper_bound && typeof f.upper_bound.text === 'string' ? f.upper_bound.text : null);

