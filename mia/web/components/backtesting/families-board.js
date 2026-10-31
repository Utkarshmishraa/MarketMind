// T-2491 (owner 30 Oct 2026 night: "look at the screen and understand what has to be done ... club them, show similar
// details in the same places ... too complex"): the Backtest › Idea families board model. Pure (unit-tested in
// tests/t2491-backtest-board.test.jsx). Input: the one read GET /api/orchestrator/backtest/families (the latest COMPLETE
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
//   trendMatrix     family x market trend (long run), signed rupees
import {familyName, moneyOrUnknown, shareOrUnknown} from './model';
import {closestView, shortDay} from './backtest-screens';
import {backtestStatus} from '@/lib/ui-core/backtest-status.js';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const count = n => Number(n || 0).toLocaleString('en-IN');
const toneOf = v => (v === null ? 'none' : v > 0 ? 'gain' : v < 0 ? 'loss' : 'none');

/** Certification state as a short chip: word + tone (never colour alone). */
export const CERT_CHIP = {
  CERTIFIED: {word: 'Certified', tone: 'ok'},
  REJECTED: {word: 'Failed holdout', tone: 'act'},
  NOT_CERTIFIED: {word: 'Not certified', tone: 'info'},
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
    };
  });
  return rows.sort((a, b) => (a.net === null) - (b.net === null) || (b.net ?? 0) - (a.net ?? 0) || a.title.localeCompare(b.title));
}

/** One scale for every row's range: symmetric around 0 (so 0 sits in the middle of every bar), from the largest size. */
export function rangeScale(rows) {
  const max = Math.max(0, ...list(rows).flatMap(r => list(r.points).map(p => Math.abs(p.v))));
  return max > 0 ? max : null;
}

/** Where a figure sits on the shared bar, in percent from the left (0 = the middle). */
export const barPos = (v, max) => (max ? Math.max(0, Math.min(100, 50 + (v / max) * 50)) : 50);

/** The counts the KPI strip shows: tested, making money, losing money, certified. */
export function familyCounts(body) {
  const rows = list(body?.families);
  const tested = rows.filter(r => num(r.expectancy_rs) !== null);
  return {total: rows.length, tested: tested.length, made: tested.filter(r => r.expectancy_rs > 0).length,
    lost: tested.filter(r => r.expectancy_rs < 0).length, certified: rows.filter(r => r.certification === 'CERTIFIED').length};
}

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
 * T-2432 as a checklist: the cells in the server's order (fewest failing checks first), each failing check with what it
 * has and what certification needs. `state`: missing (an answer from before T-2432: no card), na, empty, ok.
 */
export function certChecklist(body, limit = 3) {
  const v = closestView(body, limit);
  const raw = list(body?.closest_to_certified?.cells);
  return {
    state: v.state, reason: v.reason || null, old: v.old || null, more: v.more, bar: v.bar || null, basis: v.basis || null,
    rows: v.rows.map((r, i) => ({key: r.key, rank: r.rank, title: r.title, evidence: r.evidence, stage: r.stage,
      failing: raw[i]?.failing ?? r.checks.length,
      checks: list(raw[i]?.checks).map(c => ({id: c.id, label: c.label, ...checkFigures(c)}))})),
  };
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

/** What is wrong, in short lines (empty = nothing wrong): stale / partial / older rules, recent rows, an old list. */
export function attention(body) {
  if (!body || body.state === 'UNAVAILABLE') return [];
  const status = backtestStatus(body.freshness, {olderRules: body.state === 'OLDER_VERSION'});
  const out = [];
  if (status.kind !== 'current') out.push({id: status.kind, text: `${status.text}.`});
  if (body.state === 'OLDER_VERSION' && status.kind !== 'rules') out.push({id: 'older', text: body.older_note || 'Built for an older version of the rules.'});
  if (body.state === 'OLDER_VERSION' && body.judged_exit) out.push({id: 'exit', text: `The rules now judge the ${body.judged_exit}; these figures may have judged another exit.`});
  if (body.recent && body.recent.state !== 'OK') out.push({id: 'recent', text: `Last 20 / 60 sessions not available: ${body.recent.reason || 'no reason given'}.`});
  return out;
}

const TRENDS = [['TREND_UP', 'Up'], ['RANGE', 'Sideways'], ['TREND_DOWN', 'Down']];
/** Family x market trend (the long run split by the NIFTY daily trend), signed rupees per trade; unknown stays empty. */
export function trendMatrix(body) {
  const fams = list(body?.families).filter(f => list(f.by_regime).length);
  if (!fams.length) return null;
  return {cols: TRENDS.map(([id, label]) => ({id, label})),
    rows: familyRows({families: fams}).map(r => {
      const f = fams.find(x => `${x.family}-${x.side}` === r.key);
      return {key: r.key, title: r.title, cells: TRENDS.map(([id]) => {
        const g = list(f.by_regime).find(x => x.regime === id);
        const v = num(g?.expectancy_rs);
        return {id, text: v === null ? '—' : moneyOrUnknown(v), tone: toneOf(v), trades: g ? count(g.trades) : null};
      })};
    })};
}
