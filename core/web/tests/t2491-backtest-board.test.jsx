// T-2491 (owner 30 Oct 2026 night: "not satisfied with look and feel ... same details on multiple screens ... all text
// and nothing meaningful comes out of it until fully read ... too complex"): the Backtest board models and pages. Before
// it, Idea families opened on sentence cards (What works / What does not work / How current / How to read this / Every
// idea family in detail behind a button) and repeated the paper figures of Research › Paper; Paper
// was a wall of score cards, one per cell. Now: one ranked row per family with a signed figure and a range bar,
// certification as a have / need checklist, freshness as a KPI + one line, a card only when something is wrong; Paper:
// one row per family; the day review as a bar. Fixture reads (REPLAY / PAPER figures), no clock, no pixels. Owner 4 Nov:
// the outside calls (their comparison, form and list) are retired; the net and hit KPIs read the LIVE body's ``recent``.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const used = {paper: 0};
vi.mock('@/components/backtesting/ResearchLoop', () => ({useResearchLoopCard: () => null}));
vi.mock('@/components/paper-ledger/PaperIdeas', () => ({usePaperIdeaCards: () => []}));   // owner 16 Nov 2026 (own test)   // T-2733 (own test)
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: kind => { used.paper += 1; return globalThis.__paper?.[kind] || {data: undefined, isError: false, isPending: true}; },
  usePaperToday: () => ({data: undefined, isError: false, isPending: true}),   // T-3068 (own test)
  usePaperScorecard: () => ({data: undefined, isError: false, isPending: true}),   // owner 12 Nov 2026 (own test)
  usePaperCapital: () => ({data: undefined, isError: false, isPending: true})}));   // owner 19 Nov 2026 (own test: paper-capital.test.jsx)
vi.mock('@/hooks/usePerformance', () => ({usePerformance: () => ({data: undefined, isError: false, isPending: true}),   // T-2642 (own test)
  useResearchSummary: () => ({data: undefined, isError: false, isPending: true})}));
vi.mock('@/hooks/useDayReview', () => ({useDayReview: () => ({data: globalThis.__day, isLoading: false, isError: false}),
  useSaveFeedback: () => ({mutateAsync: async () => ({}), isPending: false})}));
vi.mock('@/components/ui', () => ({
  Chip: ({children, tone}) => <b data-chip={tone}>{children}</b>,
  useDrawer: () => ({open: vi.fn(), close: vi.fn(), openId: null}),
  useNow: () => Date.parse('2026-10-30T18:00:00+05:30'),
  PageLayout: ({kpis, cards, top, list}) => <div>
    {(kpis || []).map(k => <i key={k.id} data-kpi={k.id}>{k.label}={k.value}</i>)}
    {top}{list}
    {(cards || []).map(c => <section key={c.id} data-card={c.id} data-urgency={c.urgency} data-w={c.w || 1}>{c.title}{c.chip}{c.state === 'na' ? `NA:${c.reason}` : c.body}{c.full}{c.detail}{c.footer}</section>)}
  </div>,
}));

import {certChecklist, certifyRunView, checkFigures} from '../components/backtesting/evidence-model';
import {familyScoreRows, paperKpis} from '../components/paper-ledger/paper-board';
import BacktestPaper from '../components/paper-ledger/PaperBoard';
import {dayStory} from '../components/backtesting/day-review';
import DayReview from '../components/backtesting/DayReview';

const win = (rs, enough = true) => ({trades: 400, expectancy_rs: rs, t1_rate: 0.5, sessions: 20, enough});
const fam = (family, side, rs, {cert = 'NOT_CERTIFIED', r20 = null, r60 = null, trades = 1000, regimes = []} = {}) => ({family, side, trades, cells: 4,
  expectancy_rs: rs, t1_rate: 0.5, from_session: '2016-10-18', to_session: '2024-04-23', certification: cert, examples: {wins: [], losses: []},
  by_regime: regimes, recent: {last_20: r20, last_60: r60}});
const BODY = {
  state: 'OK', judged_exit: 'managed exit', run: {finished_at: '2026-10-30T17:15:09Z'},
  freshness: {state: 'CURRENT', stale: false, covered_through: '2026-10-30'}, basis: 'Replay data, not live results.',
  recent: {state: 'OK', windows: {20: {sessions: 20}, 60: {sessions: 60}}, previous_run: {covered_through: '2026-10-30', new_sessions: []}},
  families: [
    fam('STAGED_BREAKOUT', 'CE', -153.4, {r20: win(-351.3, false), r60: win(-610.9), regimes: [{regime: 'TREND_UP', trades: 900, expectancy_rs: -50}, {regime: 'RANGE', trades: 100, expectancy_rs: 20}]}),
    fam('STAGED_BREAKDOWN', 'PE', 71, {r20: win(369.1, false), r60: win(-93.7)}),
    fam('INTRADAY_BREAKOUT', 'CE', 42, {cert: 'CERTIFIED'}),
    fam('STAGED_BREAKOUT', 'PE', null),
  ],
  closest_to_certified: {state: 'OK', current: true, thresholds: {trades: 200, sessions: 40, t_stat: 3, fdr_q: 0.1, holdout_trades: 200},
    cells: [{family: 'STAGED_BREAKDOWN', side: 'PE', layer: 'L1', rank: 1, evidence: 'MODELLED', status: 'DEVELOPMENT_FAIL', failing: 2,
      checks: [{id: 'trades', label: 'Trades', kind: 'count', have: 150, need: 200, short: 50}, {id: 'net', label: 'Net per trade', kind: 'rupees', have: 12, need: 25},
        {id: 'p', label: 'Day-by-day t-score', kind: 'p', have: 1.234, need: 3}]}]},
};

describe('closest to passing: the missing tests named, a have / need checklist in the drawer', () => {
  it('each failing test in figures by its kind, never a sentence; the card line names the missing tests', () => {
    const v = certChecklist(BODY);
    expect(v.state).toBe('ok');
    expect(v.rows[0]).toMatchObject({title: 'Staged breakdown · PE', failing: 2, evidence: 'MODELLED / SYNTHETIC',
      missing: 'Trades, Net per trade, Day-by-day t-score'});
    expect(v.rows[0].checks.map(c => [c.label, c.have, c.need])).toEqual([['Trades', '150', '200'], ['Net per trade', '+₹12', '+₹25+'], ['Day-by-day t-score', '1.23', 'beat 3']]);
    expect(checkFigures({kind: 'share', have: 0.42, need: 0.5})).toEqual({have: '42%', need: '50%+'});
    expect(checkFigures({kind: 'text', detail: 'holdout not run'})).toEqual({have: 'holdout not run', need: ''});
  });
  it('states: from older rules, empty, unavailable, and missing (an answer from before T-2432: no card)', () => {
    expect(certChecklist({closest_to_certified: {state: 'EMPTY', current: false, cells: []}})).toMatchObject({state: 'empty', old: expect.stringMatching(/older rules/)});
    expect(certChecklist({closest_to_certified: {state: 'UNAVAILABLE', reason: 'not run'}})).toMatchObject({state: 'na', reason: 'not run'});
    expect(certChecklist({}).state).toBe('missing');
  });
});

const cell = (family, split, n, status, extra = {}) => ({family, rule_version: 'r1', gate_verdict: 'HOLD', split, status, n, min_n: 30, hits: Math.round(n / 2),
  hit_rate: status === 'OK' ? 0.57 : null, hit_rate_ci: status === 'OK' ? [0.44, 0.7] : null, ci_level: 0.95, break_even_after_costs: 0.54,
  expectancy_r: {n, mean: status === 'OK' ? 0.23 : null}, ...extra});
const recent = {weeks: 4, since: '2026-10-02', calls: 899, entered: 899, priced: 514, net_rupees_1_lot_total: -127271.17,
  score: {status: 'OK', n: 820, min_n: 30, hits: 365, hit_rate: 0.4451, hit_rate_ci: [0.41, 0.48], ci_level: 0.95, break_even_after_costs: 0.6357, expectancy_r: {mean: -0.1064}}};
const LIVE = {status: 'OK', min_n: 30, live_rows: 120, sessions: ['2026-10-29', '2026-10-30'], runs: [{built_at: '2026-10-30T10:53:22Z'}], recent,
  cells: [cell('BREAKOUT', 'development', 7, 'INSUFFICIENT_SAMPLE'), cell('INTRADAY_BREAKDOWN', 'development', 54, 'OK'),
    cell('INTRADAY_BREAKDOWN', 'holdout', 5, 'INSUFFICIENT_SAMPLE'), cell('BREAKOUT', 'holdout', 12, 'INSUFFICIENT_SAMPLE')]};

describe('Paper: one row per family, numbers first', () => {
  it('groups the scored cells by family: trades scored, how many judgeable, the judged R; judged families first', () => {
    const rows = familyScoreRows(LIVE);
    expect(rows.map(r => [r.title, r.n, r.judgedText])).toEqual([['Intraday breakdown', 59, '1 of 2 judgeable'], ['Breakout', 19, '0 of 2 judgeable']]);
    expect(rows[0].judged[0]).toMatchObject({split: 'Tuning period', hit: '57%', breakEven: '54%', tone: 'gain'});   // UI spec RP5
    expect(rows[0].judged[0].r).toMatch(/^\+?0\.23 R$/);
    expect(rows[0].cells[0].testId).toBe('ledger-cell-intraday-breakdown-r1');
  });
  // T-2507 (design 8.2): "Target 1 first" says what it measures; "Scores built" left (its time is the KPIs' age)
  it('the KPIs: scored trades, MarketMind paper net, Target 1 before the stop against break-even, replay', () => {
    const k = Object.fromEntries(paperKpis({live: LIVE, replay: {status: 'OK', cells: [1, 2]}}).map(x => [x.id, x]));
    expect(Object.keys(k)).toEqual(['paper', 'net', 'hit', 'replay']);
    expect(k.hit.label).toBe('Target 1 first');   // T-3406: short (the long label was cut off on a narrow tile)
    expect(k.paper).toMatchObject({asOf: '2026-10-30T10:53:22Z', stale: false});
    expect(k.paper).toMatchObject({value: '120', unit: 'ideas', change: '78 scored observations · minimum 30 to judge'});
    // a body without live_rows: the sum is shown, called what it is (scored observations), never trades
    const bare = Object.fromEntries(paperKpis({live: {...LIVE, live_rows: undefined}, replay: null}).map(x => [x.id, x]));
    expect(bare.paper).toMatchObject({value: '78', unit: 'scored observations', change: 'minimum 30 to judge'});
    expect(k.net).toMatchObject({value: '−₹1.27 L', change: '4 wk · 1 lot', changeKind: 'money'});
    expect(k.hit).toMatchObject({value: '45%', change: 'break-even 64%'});
    expect(k.replay).toMatchObject({value: '2', change: 'REPLAY / SIMULATED'});
  });
  it('unanswered reads say why on their KPIs; a LIVE body without recent figures says so', () => {
    const k = Object.fromEntries(paperKpis({live: null, replay: null, errors: {paper: true, replay: true}}).map(x => [x.id, x]));
    expect(k.paper.reason).toBe('the paper ledger did not answer');
    expect(k.net.reason).toBe('the paper ledger did not answer');
    expect(k.replay.reason).toBe('the replay scores did not answer');
    const old = Object.fromEntries(paperKpis({live: {...LIVE, recent: undefined}, replay: null}).map(x => [x.id, x]));
    expect(old.net.reason).toBe('no recent paper figures yet');
    expect(old.hit.reason).toBe('no recent paper figures yet');
  });
  it('the page: KPIs, the score source and Day review in the bar, the Performance cards, no outside calls and no Monitored card (retired owner 5 Nov)', () => {
    globalThis.__paper = {LIVE: {data: LIVE, isError: false, isPending: false}, REPLAY: {data: {status: 'OK', cells: []}, isError: false, isPending: false}};
    const html = renderToStaticMarkup(<BacktestPaper />);
    expect([...html.matchAll(/data-kpi="([^"]+)"/g)].map(m => m[1])).toEqual(['paper', 'net', 'hit', 'replay']);
    // T-2642: + the Performance section (matrix, what each check adds, research summary)
    expect([...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1])).toEqual(['paper-today', 'paper-capital', 'lane-scorecard', 'scores', 'sessions', 'performance', 'performance-checks',
      'research-summary']);
    expect(html).not.toMatch(/outside call|Outside call|OUTSIDE CALL/);
    expect(html).toContain('role="group" aria-label="Score source"');
    expect(html).toContain('data-testid="day-review-link"');
    expect(html).toContain('LIVE-DATA PAPER OUTCOME');   // T-2642 Part 8: the one vocabulary
    // owner 12 Nov 2026: the two rows on the face only; the card has no popup that repeated them (each row opens its own)
    expect((html.match(/data-testid="paper-family-row"/g) || []).length).toBe(2);
    const scoresCard = html.split('data-card="scores"')[1].split('data-card="sessions"')[0];
    expect(scoresCard).not.toContain('Open the details');
    expect(html).not.toMatch(/Certified|Passed all tests|Results as of|Trades tested|Scores built|by idea family/);
  });
});

describe('Day review: the day at a glance, nothing the KPIs show', () => {
  const card = (id, group, net, feedback = null) => ({idea_id: id, contract: `NIFTY ${id}`, family: 'STAGED_BREAKOUT', outcome: {group, net_rupees_1_lot: net}, feedback});
  const GROUPS = {target: 'Reached target 1', stop: 'Stopped out', other_exit: 'Closed without target or stop'};
  it('outcome segments in the service words and order, then the best and the worst card; no net, no unmarked count', () => {
    const s = dayStory({status: 'OK', groups: GROUPS, counts: {paper_net_rupees_1_lot: 1840},
      cards: [card('t1', 'target', 900, {verdict: 'worked'}), card('t2', 'target', 500), card('s1', 'stop', -450), card('e1', 'other_exit', null)]});
    expect(s.headline).toBe('4 cards: 2 reached target 1, 1 stopped out, 1 closed without target or stop.');
    expect(s.segments.map(x => [x.id, x.count])).toEqual([['target', 2], ['stop', 1], ['other_exit', 1]]);
    expect(s.best).toMatchObject({name: 'NIFTY t1', family: 'Staged breakout', text: '+₹900', tone: 'gain'});
    expect(s.worst).toMatchObject({name: 'NIFTY s1', text: '−₹450', tone: 'loss'});
    expect(JSON.stringify(s)).not.toMatch(/1,840|not marked/);
  });
  it('an empty or unanswered day says so', () => {
    expect(dayStory({status: 'OK', cards: []})).toMatchObject({headline: 'No cards were shown on this session.', segments: [], best: null});
    expect(dayStory({status: 'UNAVAILABLE'})).toBeNull();
  });
  it('the page: the day as a bar with best / worst, marks as a table, "How to read this" a drawer button (no card)', () => {
    globalThis.__day = {status: 'OK', session: '2026-10-30', groups: GROUPS, verdicts: {worked: 'Worked', did_not_work: 'Did not work', right_to_skip: 'Right to skip'},
      tags: {}, counts: {paper_net_rupees_1_lot: 450, paper_priced: 2}, period: {opens_at: '2026-10-30T15:30:00+05:30', closes_at: '2026-11-02T09:00:00+05:30'},
      cards: [card('t1', 'target', 900, {verdict: 'worked'}), card('s1', 'stop', -450)]};
    const html = renderToStaticMarkup(<DayReview />);
    expect([...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1])).toEqual(['story', 'families']);
    expect(html).toContain('data-testid="day-review-best"');
    expect(html).toContain('data-testid="day-review-worst"');
    expect(html).toMatch(/<table[^>]*data-testid="day-review-families"/);
    expect(html).toContain('data-testid="day-review-help"');
    expect([...html.matchAll(/data-review-card="([^"]+)"/g)].map(m => m[1]).sort()).toEqual(['s1', 't1']);
  });
});

// T-2870 / T-2871 (live 5 Nov: no holdout sessions, cumulative trials, DSR or PBO anywhere on Backtest) and T-2923 (the
// recent-sessions-only idea types, summary.recent_only_families, were not shown): two cards beside the long-run table
describe('the last certification run (T-3273: a section of the Backtest Details drawer)', () => {
  const RUN = {trials: 412, run_trials: 130, fdr_trials: 9, holdout: {from: '2024-04-30', to: '2026-11-04', sessions: 620},
    dsr: {measured: 2, cells: 6, best: 0.62, reason: null}, pbo: {state: 'OK', pbo: 0.4211, splits: 70, trials: 412, reason: null}};
  const RECENT_ONLY = [{family: 'INTRADAY_BREAKDOWN', side: 'PE', basis: 'RECENT_ONLY', trades: 235, expectancy_rs: 233.86, sessions: 13, enough: false,
    minimum: {min_trades: 200, min_sessions: 40}, certification: 'NOT_CERTIFIED',
    text: 'Recent sessions only: 235 modelled trades over 13 sessions of the last 60 tested (holdout, not certified); no trade in the development sessions'}];
  const body = {...BODY, recent_only_families: RECENT_ONLY,
    closest_to_certified: {...BODY.closest_to_certified, generated_at: '2026-11-04T11:27:58Z', run: RUN}};
  it('the run figures as glance rows: holdout sessions, trials so far, deflated Sharpe and PBO (report only)', () => {
    const v = certifyRunView(body, () => '4 Nov, 16:57 IST');
    expect(v.rows.map(r => [r.label, r.value])).toEqual([['Holdout', '620 sessions'], ['Trials so far', '412'],
      ['Deflated Sharpe', '0.62'], ['Overfitting chance', expect.stringMatching(/^42/)]]);
    expect(v.rows[1].sentence).toBe('412 trials counted across every run (130 in this run); the false-discovery test covered 9 cells.');
    expect(v.rows.slice(2).every(r => /Report only, never a test\.$/.test(r.sentence))).toBe(true);
    expect(v.when).toBe('Last certification run 4 Nov, 16:57 IST');
    const none = certifyRunView({closest_to_certified: {run: {...RUN, dsr: {measured: 0, best: null, reason: '2 observations (needs 3)'},
      pbo: {state: 'UNAVAILABLE', reason: 'no trial has per-block results'}}}});
    expect(none.rows.slice(2).map(r => r.value)).toEqual(['Not measured', 'Not measured']);
    expect(none.rows[3].sentence).toMatch(/not measured: no trial has per-block results/);
    expect(certifyRunView(BODY)).toBeNull();   // an answer without the run figures: no card
  });
});

describe('every Backtest tab loads on the one layout', () => {
  it('T-3404: the Results and Test pages and the Details drawer modules load', async () => {
    for (const load of [() => import('../components/backtesting/ResultsTab'), () => import('../components/backtesting/TestTab'),
      () => import('../components/backtesting/DetailsDrawer')]) expect(typeof (await load()).default).toBe('function');
  });
});
