// T-2491 (owner 30 Oct 2026 night: "look at the screen and understand what has to be done ... club them, show similar
// details in the same places ... too complex"): the Backtest › Idea families board model. Pure (unit-tested in
// tests/t2491-backtest-board.test.jsx). The long run by market trend is each idea type's drawer only (T-2507). Input: the one read GET /api/ideas/backtest/families (the latest COMPLETE
// nightly run per idea family and side, freshness, rules version, recent windows, judged_exit (T-2421) and
// closest_to_certified (T-2432)). It ranks, labels and places the server's figures; it computes no statistic of its own
// and unknown stays unknown (never 0). REPLAY figures, advisory (D-011); nothing here approves, sizes or places a trade.
//   familyRows      ONE ranked row per family and side (replaces the "What works" / "What does not work" text cards):
//                   name · side, net per trade after costs (long run, the gate's basis) signed and coloured, a small
//                   range of that figure over the last 20 / last 60 sessions and the long run, trades, certification.
//   rangeScale      one shared scale for every row's range (so the bars compare across rows)
//   certChecklist   closest to certified as a checklist: each failing check, have / need (no prose)
//   attention       what is wrong (results not current, older rules, partial data, recent rows missing) in short lines
//   statusLine      the one line under the KPIs: exit judged, results through, run time (replaces the "How current" card)
import {familyName, moneyOrUnknown, shareOrUnknown} from './model';
import {closestView, shortDay} from './backtest-screens';
import {backtestStatus} from '@/lib/ui-core/backtest-status.js';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => Number(n || 0).toLocaleString('en-IN');
const toneOf = v => (v === null ? 'none' : v > 0 ? 'gain' : v < 0 ? 'loss' : 'none');

/** The test result as a short chip: word + tone (never colour alone). T-2507: "Certified" reads "Passed all tests". */
export const CERT_CHIP = {
  CERTIFIED: {word: 'Passed all tests', tone: 'ok'},
  REJECTED: {word: 'Failed holdout', tone: 'act'},
  NOT_CERTIFIED: {word: 'Not passed yet', tone: 'info'},
};
export const certChip = c => CERT_CHIP[c] || {word: 'Not known', tone: 'info'};

/** The verdict word of one figure: made / lost money after costs, or not tested (never "unproven" next to a figure). */
export const verdictWord = v => (v === null ? 'Not tested' : v > 0 ? 'Makes money' : v < 0 ? 'Loses money' : 'Breaks even');

/**
 * One row per family and side, ranked: the long-run figure after costs best first; families with no figure last
 * (counted as not tested, never as a loss). `range` = the figures this family has (last 20, last 60, long run).
 */
export function familyRows(body) {
  const recentOk = body?.recent?.state === 'OK';
  const rows = list(body?.families).map(f => {
    const net = num(f.expectancy_rs);
    const r20 = recentOk ? f.recent?.last_20 || null : null;
    const r60 = recentOk ? f.recent?.last_60 || null : null;
    const points = [
      {id: 'last20', label: 'Last 20 sessions', v: num(r20?.expectancy_rs), few: r20?.enough === false},
      {id: 'last60', label: 'Last 60 sessions', v: num(r60?.expectancy_rs), few: r60?.enough === false},
      {id: 'long', label: 'Long run', v: net, few: false},
    ].filter(p => p.v !== null);
    const vals = points.map(p => p.v);
    const cert = certChip(f.certification);
    return {
      key: `${f.family}-${f.side}`, id: `fam-${f.family}-${f.side}`, family: f.family, side: f.side,
      title: `${familyName(f.family)} · ${f.side}`, net, netText: net === null ? 'Not tested' : moneyOrUnknown(net), tone: toneOf(net),
      word: verdictWord(net),
      recent: num(r20?.expectancy_rs) === null ? null : {text: moneyOrUnknown(r20.expectancy_rs), tone: toneOf(r20.expectancy_rs), few: r20.enough === false},
      points, low: vals.length ? Math.min(...vals) : null, high: vals.length ? Math.max(...vals) : null,
      trades: num(f.trades), tradesText: count(f.trades), hit: shareOrUnknown(f.t1_rate),
      years: f.from_session && f.to_session ? `${String(f.from_session).slice(0, 4)}–${String(f.to_session).slice(0, 4)}` : null,
      cert: {state: f.certification || null, ...cert},
      horizon: horizonText(f.horizon),
      // T-2997: a figure from MODELLED option prices is an upper bound of the recorded prices (the server's words)
      bound: boundText(f),
    };
  });
  return rows.sort((a, b) => (a.net === null) - (b.net === null) || (b.net ?? 0) - (a.net ?? 0) || a.title.localeCompare(b.title));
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

/** One scale for every row's range: symmetric around 0 (so 0 sits in the middle of every bar), from the largest size. */
export function rangeScale(rows) {
  const max = Math.max(0, ...list(rows).flatMap(r => list(r.points).map(p => Math.abs(p.v))));
  return max > 0 ? max : null;
}

/** Where a figure sits on the shared bar, in percent from the left (0 = the middle). */
export const barPos = (v, max) => (max ? Math.max(0, Math.min(100, 50 + (v / max) * 50)) : 50);

const CHECK_NUM = v => (Math.round(v * 100) / 100).toLocaleString('en-IN');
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

/**
 * T-2923 (follow-up of T-2901): the idea types that have only recent-session evidence (summary.recent_only_families:
 * no trade in the development sessions, so no long-run figure and no certification), beside the long-run table and
 * labelled as such. The server's figures and words; one row each.
 */
/** T-2997: the server's upper-bound words of a row built from MODELLED option prices; null for a real-price row. */
export const boundText = f => (f && f.upper_bound && typeof f.upper_bound.text === 'string' ? f.upper_bound.text : null);

export function recentOnlyRows(body) {
  return list(body?.recent_only_families).map(r => {
    const v = num(r.expectancy_rs);
    const min = r.minimum || {};
    return {key: `${r.family}-${r.side}`, title: `${familyName(r.family)} · ${r.side}`, netText: moneyOrUnknown(v), tone: toneOf(v),
      value: `${moneyOrUnknown(v)} per trade`,
      trades: `${count(r.trades)} trades · ${count(r.sessions)} sessions${r.enough ? '' : ` (needs ${count(min.min_trades)} trades over ${count(min.min_sessions)} sessions)`}`,
      cert: certChip(r.certification), text: r.text || 'Recent sessions only: not a long-run figure.', bound: boundText(r)};
  });
}

/** The exit the figures judge (T-2421), short; null when the answer does not say. */
export function exitText(body) {
  return body?.judged_exit ? `Figures judge the ${body.judged_exit}, after costs` : null;
}

/** The one status line under the KPIs (the old "How current" card): exit judged, results through, run time. */
export function statusLine(body, istStamp = v => v) {
  const status = backtestStatus(body?.freshness, {olderRules: body?.state === 'OLDER_VERSION'});
  return {kind: status.kind, tone: status.tone, exit: exitText(body) || 'The exit judged is not stated',
    through: shortDay(body?.freshness?.covered_through), short: status.short,
    run: body?.run?.finished_at ? `run ${istStamp(body.run.finished_at)}` : 'run time not reported'};
}

/** What is wrong (empty = nothing wrong): stale / partial / older rules, recent rows, an old list. T-2532: each issue is a
 *  glance row, `label` and a short `value` on the card face, `text` its sentence in the drawer. */
export function attention(body) {
  if (!body || body.state === 'UNAVAILABLE') return [];
  const status = backtestStatus(body.freshness, {olderRules: body.state === 'OLDER_VERSION'});
  const out = [];
  if (status.kind !== 'current') out.push({id: status.kind, label: 'Results', value: status.short.charAt(0).toUpperCase() + status.short.slice(1), text: `${status.text}.`});
  if (body.state === 'OLDER_VERSION' && status.kind !== 'rules') out.push({id: 'older', label: 'Rules', value: 'Older version', text: body.older_note || 'Built for an older version of the rules.'});
  if (body.state === 'OLDER_VERSION' && body.judged_exit) out.push({id: 'exit', label: 'Exit judged', value: 'May differ', text: `The rules now judge the ${body.judged_exit}; these figures may have judged another exit.`});
  if (body.recent && body.recent.state !== 'OK') out.push({id: 'recent', label: 'Last 20 / 60 sessions', value: 'Not available', text: `Last 20 / 60 sessions not available: ${body.recent.reason || 'no reason given'}.`});
  return out;
}
