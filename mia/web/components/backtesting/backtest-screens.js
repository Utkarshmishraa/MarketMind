// T-1403 P6 (T-1394 section 6.7): the Backtest KPI strips and family cards on the one-layout template. Pure (unit-tested
// in tests/t1403-page-screens.test.js). Inputs are the read bodies: GET /api/orchestrator/backtest/families (the
// latest COMPLETE nightly run per idea family and side, its freshness and rules version) and GET
// /api/orchestrator/paper-ledger?kind=LIVE|REPLAY (server-scored paper cells). Formatting and colour rules only: every
// figure, verdict and state comes from the server; unknown stays unknown (never 0). Replay / paper figures are labelled
// as such; nothing here approves, sizes or places a trade.
import {familiesView, familyName, rupees} from './model';

const list = v => (Array.isArray(v) ? v : []);
const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
/** "2026-10-21" -> "21 Oct" */
export const shortDay = d => {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(d || ''));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : null;
};
/** The made / lost word of a family: no "Unproven" next to a negative figure (spec 6.7). */
export const resultWord = v => (v === null || v === undefined ? 'Not tested' : v > 0 ? 'Made money' : v < 0 ? 'Lost money in testing' : 'Broke even');
const STALE_AFTER_S = 36 * 3600;   // the nightly run: a day and a half old is stale

/**
 * Idea families KPIs (spec 6.7): Idea families, Made money, Lost money, Trades tested, Results through, Paper results.
 * `families` / `paper` are the bodies (undefined while not read, null when the read failed).
 */
export function familyKpis({families, paper, errors = {}}) {
  const rows = list(families?.families);
  const fresh = families?.freshness || {};
  const runAt = families?.run?.finished_at || null;
  const wait = (id, label, help, source, failed, why) => (failed ? {id, label, value: null, reason: why, help, source}
    : {id, label, value: null, loading: true, help, source});
  const failedWhy = 'the backtest results did not answer';
  if (!families || families.state === 'UNAVAILABLE') {
    const why = families ? `Backtest results unavailable: ${families.reason || 'no reason given'}` : failedWhy;
    const failed = Boolean(families) || errors.families;
    return [
      wait('families', 'Idea families', 'Idea families with a nightly result', 'families.length', failed, why),
      wait('made', 'Made money', 'Families whose average trade made money after costs', 'families[].expectancy_rs > 0', failed, why),
      wait('lost', 'Lost money', 'Families whose average trade lost money after costs', 'families[].expectancy_rs < 0', failed, why),
      wait('trades', 'Trades tested', 'Modelled trades in the latest run', 'sum families[].trades', failed, why),
      wait('through', 'Results through', 'The last session the latest complete run covers', 'freshness.covered_through', failed, why),
      paperKpi(paper, errors),
    ];
  }
  const tested = rows.filter(r => num(r.expectancy_rs) !== null);
  const made = tested.filter(r => r.expectancy_rs > 0).length;
  const lost = tested.filter(r => r.expectancy_rs < 0).length;
  const trades = rows.reduce((n, r) => n + (num(r.trades) || 0), 0);
  const years = rows.flatMap(r => [r.from_session, r.to_session]).filter(Boolean).map(s => String(s).slice(0, 4)).sort();
  const older = families.state === 'OLDER_VERSION';
  const base = {asOf: runAt, staleAfterS: STALE_AFTER_S};
  return [
    {id: 'families', label: 'Idea families', value: String(rows.length), change: 'family and side', state: 'info', ...base,
      help: 'Idea families (each side counted) with a result in the latest nightly run.', source: 'backtest/families families.length'},
    {id: 'made', label: 'Made money', value: String(made), unit: made === 1 ? 'family' : 'families', change: 'after costs', changeValue: made ? 1 : undefined, changeKind: 'money',
      state: made ? 'ok' : 'info', ...base, help: 'Families whose average modelled trade made money after modelled costs.', source: 'families[].expectancy_rs > 0'},
    {id: 'lost', label: 'Lost money', value: String(lost), unit: lost === 1 ? 'family' : 'families', change: 'held from alerts', changeValue: lost ? -1 : undefined, changeKind: 'money',
      state: lost ? 'crit' : 'ok', ...base, help: 'Families whose average modelled trade lost money after costs; the gate holds their ideas from alerts.', source: 'families[].expectancy_rs < 0'},
    {id: 'trades', label: 'Trades tested', value: trades.toLocaleString('en-IN'), change: years.length ? `${years[0]}-${years[years.length - 1]}` : undefined, state: 'info', ...base,
      help: 'Modelled trades in the latest run, all families.', source: 'sum families[].trades, from_session / to_session'},
    {id: 'through', label: 'Results through', value: shortDay(fresh.covered_through) || (fresh.state ? 'Unknown' : null),
      change: older ? 'older rules' : fresh.stale ? 'not current' : 'current', state: older || fresh.stale ? 'act' : 'ok', ...base,
      reason: fresh.covered_through ? undefined : fresh.message || 'no covered session reported',
      help: `${fresh.message || 'The last session the latest complete run covers.'}${older ? ` ${families.older_note || ''}` : ''}`,
      source: 'freshness.covered_through, freshness.state, run.finished_at; state OLDER_VERSION'},
    paperKpi(paper, errors),
  ];
}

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

/** One card per family and side: rupees per trade after costs first (the answer), trades and Target 1 rate. */
export function familyCards(families, istStamp) {
  const view = familiesView(families, istStamp);
  if (!view) return {cards: [], view: null};
  const raw = list(families?.families);
  const cards = view.rows.map((r, i) => {
    const f = raw[i] || {};
    const v = num(f.expectancy_rs);
    return {id: `fam-${r.key}`, family: r.family, title: `${r.name} · ${r.side}`, value: v === null ? 'Not tested' : `${rupees(v)}`,
      tone: v === null ? 'info' : v > 0 ? 'ok' : v < 0 ? 'crit' : 'info', word: resultWord(v),
      line: `per trade after costs · ${r.trades} trades · Target 1 hit ${r.t1}`, sessions: r.sessions, verdict: r.verdict,
      // spec 6.7: no "Unproven" next to a figure; the holdout verdict in plain words
      certWord: r.certification === 'NOT_CERTIFIED' ? 'not certified yet' : r.verdict,
      certification: r.certification, examples: r.examples, examplesLabel: r.examplesLabel, row: r};
  });
  return {cards, view};
}

export {familyName};
