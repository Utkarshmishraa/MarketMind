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

const used = {paper: 0};   // owner 16 Nov 2026 (own test)   // T-2733 (own test)
vi.mock('@/hooks/usePaperLedger', () => ({usePaperLedger: kind => { used.paper += 1; return globalThis.__paper?.[kind] || {data: undefined, isError: false, isPending: true}; },
  usePaperToday: () => ({data: undefined, isError: false, isPending: true}),   // T-3068 (own test)
  usePaperScorecard: () => ({data: undefined, isError: false, isPending: true}),   // owner 12 Nov 2026 (own test)
  usePaperCapital: () => ({data: undefined, isError: false, isPending: true})}));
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
    // the all-trades total of a type, rule versions together, beside its cells
    const total = familyScoreRows({...LIVE, families: [{family: LIVE.cells[0].family, status: 'OK', n: 40, min_n: 30, hit_rate: 0.5, expectancy_r: {mean: -0.1}}]});
    expect(total[0].all).toMatchObject({n: 40, judged: true, hit: '50%'});
    expect(rows[0].cells[0].testId).toBe('ledger-cell-intraday-breakdown-r1');
  });
  // T-2507 (design 8.2): "Target 1 first" says what it measures; "Scores built" left (its time is the KPIs' age)
  it('the KPIs: scored trades, MarketMind paper net, Target 1 before the stop against break-even', () => {
    const k = Object.fromEntries(paperKpis({live: LIVE}).map(x => [x.id, x]));
    expect(Object.keys(k)).toEqual(['paper', 'net', 'hit']);
    expect(k.hit.label).toBe('Target 1 first');   // T-3406: short (the long label was cut off on a narrow tile)
    expect(k.paper).toMatchObject({asOf: '2026-10-30T10:53:22Z', stale: false});
    expect(k.paper).toMatchObject({value: '120', unit: 'ideas', change: '78 scored observations · minimum 30 to judge'});
    // a body without live_rows: the sum is shown, called what it is (scored observations), never trades
    const bare = Object.fromEntries(paperKpis({live: {...LIVE, live_rows: undefined}}).map(x => [x.id, x]));
    expect(bare.paper).toMatchObject({value: '78', unit: 'scored observations', change: 'minimum 30 to judge'});
    expect(k.net).toMatchObject({value: '−₹1.27 L', change: '4 wk · 1 lot', changeKind: 'money'});
    expect(k.hit).toMatchObject({value: '45%', change: 'break-even 64%'});
  });
  it('unanswered reads say why on their KPIs; a LIVE body without recent figures says so', () => {
    const k = Object.fromEntries(paperKpis({live: null, errors: {paper: true}}).map(x => [x.id, x]));
    expect(k.paper.reason).toBe('the paper ledger did not answer');
    expect(k.net.reason).toBe('the paper ledger did not answer');
    const old = Object.fromEntries(paperKpis({live: {...LIVE, recent: undefined}}).map(x => [x.id, x]));
    expect(old.net.reason).toBe('no recent paper figures yet');
    expect(old.hit.reason).toBe('no recent paper figures yet');
  });
  it('the page: three key numbers, Day review in the bar, the day\'s trades and one score table; no order wording beyond the bar', () => {
    globalThis.__paper = {LIVE: {data: LIVE, isError: false, isPending: false}};
    const html = renderToStaticMarkup(<BacktestPaper />);
    expect([...html.matchAll(/data-kpi="([^"]+)"/g)].map(m => m[1])).toEqual(['paper', 'net', 'hit']);
    expect([...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1])).toEqual(['paper-today', 'scores']);
    expect(html).toContain('data-testid="day-review-link"');
    expect(html).toContain('LIVE-DATA PAPER OUTCOME');   // T-2642 Part 8: the one vocabulary
    expect((html.match(/data-testid="paper-family-row"/g) || []).length).toBe(2);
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
