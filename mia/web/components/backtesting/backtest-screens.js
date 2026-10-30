// T-1403 P6 (T-1394 section 6.7): the Backtest KPI strips and family cards on the one-layout template. Pure (unit-tested
// in tests/t1403-page-screens.test.js). Inputs are the read bodies: GET /api/orchestrator/backtest/families (the
// latest COMPLETE nightly run per idea family and side, its freshness and rules version) and GET
// /api/orchestrator/paper-ledger?kind=LIVE|REPLAY (server-scored paper cells). Formatting and colour rules only: every
// figure, verdict and state comes from the server; unknown stays unknown (never 0). Replay / paper figures are labelled
// as such; nothing here approves, sizes or places a trade.
import {familiesView, familyName, pct, rupees} from './model';
import {backtestStatus} from '@/lib/ui-core/backtest-status.js';
import {LEARN} from './teaching';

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
  // T-1738 / T-2079: the one wording of the Desk banner and this page (lib/ui-core/backtest-status.js)
  const status = backtestStatus(fresh, {olderRules: older});
  const base = {asOf: runAt, staleAfterS: STALE_AFTER_S};
  return [
    {id: 'families', label: 'Idea families', value: String(rows.length), change: 'family and side', state: 'info', ...base,
      help: 'Idea families (each side counted) with a result in the latest nightly run.', source: 'backtest/families families.length'},
    {id: 'made', label: 'Made money', value: String(made), unit: made === 1 ? 'family' : 'families', change: 'after costs', changeValue: made ? 1 : undefined, changeKind: 'money',
      state: made ? 'ok' : 'info', ...base, help: 'Families whose average modelled trade made money after modelled costs.', source: 'families[].expectancy_rs > 0'},
    {id: 'lost', label: 'Lost money', value: String(lost), unit: lost === 1 ? 'family' : 'families', change: 'advisory', changeValue: lost ? -1 : undefined, changeKind: 'money',
      // T-1535: a historical loss is a calm fact (advisory, D-011), never the red "act now" state
      state: 'info', ...base, help: 'Families whose average modelled trade lost money after costs; the backtest verdict is advisory (D-011) and never holds a card.', source: 'families[].expectancy_rs < 0'},
    {id: 'trades', label: 'Trades tested', value: trades.toLocaleString('en-IN'), change: years.length ? `${years[0]}-${years[years.length - 1]}` : undefined, state: 'info', ...base,
      help: 'Modelled trades in the latest run, all families.', source: 'sum families[].trades, from_session / to_session'},
    {id: 'through', label: 'Results through', value: shortDay(fresh.covered_through) || (fresh.state ? 'Unknown' : null),
      change: status.short, state: status.tone, ...base,
      reason: fresh.covered_through ? undefined : fresh.message || 'no covered session reported',
      help: `${status.text}.${older ? ` ${families.older_note || ''}` : ''}`,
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

/** T-1478: what a family card's figure covers (the server's `cells` count; unknown stays unsaid as a number). */
export const familyScope = f => `family total over ${num(f?.cells) !== null ? `${Number(f.cells).toLocaleString('en-IN')} cells` : 'every cell'} (all regimes and symbols)`;

const TREND_NAMES = {TREND_UP: 'Trending up', RANGE: 'Sideways', TREND_DOWN: 'Trending down', unknown: 'Trend unknown'};
const count = n => Number(n || 0).toLocaleString('en-IN');
const span = w => (w?.from_session && w?.to_session ? `${shortDay(w.from_session)}–${shortDay(w.to_session)}` : null);
const fewWord = f => (f?.enough === false ? ' · too few to judge' : '');
const days = list => (list.length === 1 ? shortDay(list[0]) : `${shortDay(list[0])}–${shortDay(list[list.length - 1])}`);

/** The plain "what this means" line: recent against the long run, and whether the recent sample can be trusted. */
export function familyMeaning(recent, longRun) {
  const now = num(recent?.expectancy_rs);
  if (now === null) {
    if (longRun === null) return 'Not tested yet: no result to read.';
    return `${longRun > 0 ? 'Made' : 'Lost'} money over the long run; the newest sessions show after the next nightly run.`;
  }
  const words = longRun === null ? (now > 0 ? 'Made money lately; no long-run result yet.' : 'Lost money lately; no long-run result yet.')
    : now > 0 && longRun > 0 ? 'Made money lately and over the long run.'
      : now > 0 ? 'Doing better lately than its long-run loss.'
        : longRun > 0 ? 'Doing worse lately than its long run.'
          : now > longRun ? 'Still losing lately, but less than over the long run.'
            : 'Losing lately, and more than over the long run.';
  return `${words}${recent.enough === false ? ' The recent sample is below the certification minimum, so it may be luck.' : ''}`;
}

/** What the newest run added for one family: the sessions after the previous run's last covered session. */
export function sinceLine(recent, previous) {
  if (!previous) return null;
  const added = list(previous.new_sessions);
  if (!previous.covered_through) return 'No earlier run to compare with yet.';
  if (!added.length) return 'No new session since the previous run.';
  const head = `The newest run added ${added.length} session${added.length === 1 ? '' : 's'} (${days(added)})`;
  const f = recent?.since_previous_run;
  return f ? `${head}: ${count(f.trades)} trades, ${rupees(f.expectancy_rs)} each.` : `${head}: no trade of this family.`;
}

/**
 * T-2341 (owner 29 Oct: "4 cards and one card with same details ... doesn't look to have changed since inception"): one
 * card per family and side and no summary card repeating them. The headline is the last 20 tested sessions (what the
 * newest days did); the 60-session window, the long run (development sessions, which a new session never enters) and
 * what the newest run added sit under it, each figure once; the drawer adds the long run by market trend, the
 * loss-filter effect and the real-option sample. Every figure comes from GET backtest/families; unknown stays unknown.
 */
export function familyCards(families, istStamp) {
  const view = familiesView(families, istStamp);
  if (!view) return {cards: [], view: null};
  const raw = list(families?.families);
  const recentHead = families?.recent?.state === 'OK' ? families.recent : null;
  const win = recentHead?.windows || {};
  const cards = view.rows.map((r, i) => {
    const f = raw[i] || {};
    const longRun = num(f.expectancy_rs);
    const recent = recentHead ? f.recent || null : null;
    const r20 = recent?.last_20 || null, r60 = recent?.last_60 || null;
    const head = num(r20?.expectancy_rs) !== null ? r20.expectancy_rs : longRun;
    const lead = num(r20?.expectancy_rs) !== null ? 'recent' : 'long';
    const longFigures = `${count(f.trades)} trades · Target 1 hit ${r.t1} · ${familyScope(f)}`;
    // T-1478: the family total over every cell (all regimes and symbols), so it never reads as a Desk card's own cell
    const line = lead === 'long' ? `per trade after costs · ${longFigures}` : `Long run ${r.sessions} (development sessions): ${rupees(longRun)} per trade · ${longFigures}`;
    const lines = [
      lead === 'recent' ? {id: 'last20', text: `Last ${win['20']?.sessions ?? 20} sessions${span(win['20']) ? ` (${span(win['20'])})` : ''}: ${count(r20.trades)} trades · Target 1 hit ${pct(r20.t1_rate)}${fewWord(r20)}`} : null,
      r60 ? {id: 'last60', text: `Last ${win['60']?.sessions ?? 60} sessions${span(win['60']) ? ` (${span(win['60'])})` : ''}: ${rupees(r60.expectancy_rs)} per trade · ${count(r60.trades)} trades${fewWord(r60)}`} : null,
      {id: 'long', text: line},
      recentHead ? {id: 'since', text: sinceLine(recent, recentHead.previous_run)} : null,
    ].filter(x => x && x.text);
    const lf = recent?.loss_filter;
    const real = recent?.real_option;
    return {id: `fam-${r.key}`, family: r.family, title: `${r.name} · ${r.side}`, value: head === null ? 'Not tested' : `${rupees(head)}`,
      valueLabel: lead === 'recent' ? `per trade after costs, last ${win['20']?.sessions ?? 20} sessions` : 'per trade after costs, long run',
      // T-1535: money wears the direction colours (gain up / loss down) with its sign; the chip stays neutral, never red
      tone: head === null ? 'none' : head > 0 ? 'gain' : head < 0 ? 'loss' : 'none', word: resultWord(head),
      line, lines, meaning: familyMeaning(lead === 'recent' ? r20 : null, longRun),
      regimes: list(f.by_regime).map(g => ({key: g.regime, text: `${TREND_NAMES[g.regime] || g.regime}: ${rupees(g.expectancy_rs)} per trade · ${count(g.trades)} trades`})),
      lossFilter: !recentHead ? null : lf
        ? `Last ${lf.sessions} sessions: the loss filters held back ${count(lf.filtered_trades)} trades that would have made ${rupees(lf.filtered_expectancy_rs)} each; without the filters the average would be ${rupees(lf.old_rule?.expectancy_rs)} per trade.`
        : `Last ${win['60']?.sessions ?? 60} sessions: the loss filters held back no trade of this family.`,
      realOption: !recentHead ? null : real
        ? `${count(real.trades)} trades on real option prices, ${rupees(real.expectancy_rs)} each${fewWord(real)}.`
        : 'No trade on real option prices yet.',
      learn: lead === 'recent' ? [LEARN.recent] : [],
      learnDetail: [LEARN.regime, LEARN.lossFilter, LEARN.realOption],
      sessions: r.sessions, verdict: r.verdict,
      // spec 6.7: no "Unproven" next to a figure; the holdout verdict in plain words
      certWord: r.certification === 'NOT_CERTIFIED' ? 'not certified yet' : r.verdict,
      certification: r.certification, examples: r.examples, examplesLabel: r.examplesLabel, row: r};
  });
  return {cards, view};
}

/** The "How to read this" card: replay label, the advisory rule (D-011), the run stamp and why recent rows may be missing. */
export function howToRead(families, view) {
  const recent = families?.recent;
  return {
    lines: ['Per trade after costs, on past sessions. Not a forecast.', LEARN.advisory],
    recentNote: recent && recent.state !== 'OK' ? `Recent sessions unavailable: ${recent.reason || 'no reason given'}.` : null,
    basis: [view?.basis, recent?.state === 'OK' ? recent.basis : null].filter(Boolean),
    learn: [LEARN.longRun],
  };
}

const CHECK_NUM = v => (Math.round(v * 100) / 100).toLocaleString('en-IN');
const STAGE = {
  DEVELOPMENT_FAIL: 'Still short on the first test (the development days)',
  PENDING_HOLDOUT_SAMPLE: 'Passed the first test; waiting for enough holdout trades',
  FAILED: 'Failed its one holdout test',
  REFUSED_SPENT_HOLDOUT: 'Its holdout days are already used',
  REFUSED_REPEAT: 'Its holdout was already judged',
};
const EVIDENCE = {REAL_OPTION: 'real option prices', EQUITY: 'share prices', MODELLED: 'modelled option prices'};

/** One missed check in plain words: what it has, what certification needs, by how much it is short. */
export function checkText(c) {
  const have = num(c.have), need = num(c.need), short = num(c.short);
  if (c.kind === 'text' || have === null || need === null) return c.detail || 'cannot be measured yet';
  if (c.kind === 'rupees') return `${rupees(have)} per trade, needs ${rupees(need)} or more`;
  if (c.kind === 'share') return `${pct(have)}, needs ${pct(need)} or more`;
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
  if (c.state === 'UNAVAILABLE') return {state: 'na', reason: c.reason || 'no certification result yet', rows: [], more: 0};
  const all = list(c.cells);
  const t = c.thresholds || {};
  return {
    state: all.length ? 'ok' : 'empty', rows: all.slice(0, limit).map(r => ({
      key: `${r.family}|${r.side}|${r.layer}`, rank: r.rank, title: `${familyName(r.family)} · ${r.side}`,
      evidence: EVIDENCE[r.evidence] || 'modelled prices', stage: STAGE[r.status] || 'Not certified yet',
      misses: `${r.failing} ${r.failing === 1 ? 'check' : 'checks'} to pass`,
      checks: list(r.checks).map(k => ({id: k.id, label: k.label, text: checkText(k)})),
    })), more: Math.max(0, all.length - limit),
    old: c.current === false ? 'This list comes from a certification run for older rules.' : null,
    bar: `Certification needs ${t.trades ?? '?'} trades, ${t.sessions ?? '?'} trading days, a day-by-day t-score of ${t.t_stat ?? '?'}, `
      + `the false-discovery test at ${t.fdr_q ?? '?'} and ${t.holdout_trades ?? '?'} holdout trades.`,
    basis: c.basis || null,
  };
}

export {familyName};
