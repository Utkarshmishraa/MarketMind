// T-3273 (owner 8 Nov 2026, Backtest rebuild): the Backtest page reads ONE prepared view per tab (GET /api/ideas/backtest/
// view/<tab>) and shows labels + numbers + one status word: Families (one table with the evidence grade), My strategies
// (the cards and their order), Research rules (by market type, the edge over plain buying), Test a day (with the options
// lane block), tonight's run in one header line and everything else in one Details drawer. A part the server could not
// read says "could not be read" with its reason. No ticket number or served ALL_CAPS code is on screen. Fails on the old
// code: the old page made three reads (families, stages, the register), had no grade, no equity curve and no run line.
// SIMULATED fixture reads, fixed clock, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const F = vi.hoisted(() => ({views: {}, keys: [], errors: {}}));
const read = vi.hoisted(() => (data, error = null) => ({data, error, isError: Boolean(error), isPending: !data && !error, isFetching: false,
  status: error ? 'error' : 'success', refetch: () => {}}));
vi.mock('@tanstack/react-query', async (orig) => ({...(await orig()), useQueryClient: () => ({invalidateQueries() {}}), useQuery: ({queryKey}) => {
  const key = queryKey.join('/');
  F.keys.push(key);
  const tab = /backtest-view\/([\w-]+)/.exec(key)?.[1];
  return tab ? read(F.views[tab], F.errors[tab]) : read(undefined);
}}));
vi.mock('@/lib/app-access', async (orig) => ({...(await orig()), useOnThisPc: () => true}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], top}) => <div>{top}{cards.map(c => <section key={c.id} data-card={c.id}><h2>{c.title}</h2>{c.chip}
    {c.state === 'na' ? <p>{c.reason}</p> : c.body}{c.full}</section>)}</div>}));

import {curveOf, familyRows, gapRows, gradeCounts, runLine, unreadable} from '../components/backtesting/view-model.js';
import {marketCellRows, ruleName, waitingCount} from '../components/backtesting/research-cells.js';
import {optionLaneModel} from '../components/backtesting/option-lane.js';

const NOW = Date.parse('2026-11-09T09:00:00+05:30');
const RUN = {backtest: {state: 'CURRENT', finished_at: '2026-11-08T10:07:23Z', freshness: {state: 'CURRENT', stale: false, covered_through: '2026-11-06'}},
  research: {state: 'OK', session: '2026-11-06', built_at: '2026-11-06T17:40:00Z', rules: 84, failed: 0, waiting: 0}};
const REG = {family: 'STAGED_BREAKOUT', label: 'Staged breakout', kind: 'IDEA_FAMILY', stage: 'UNCALIBRATED', stage_reason: 'reaches the inbox',
  rule_version: {label: 'staged-v3', version: 'staged-v3@abc'}, changelog: [], changelog_state: 'OK', evidence: {}, trend: {state: 'INSUFFICIENT'}, shadow: {observed: 0},
  live: {state: 'OK', cells: [], headline: {status: 'OK', n: 42, min_n: 30, hit_rate: 0.55, expectancy_r: 0.12}},
  backtest: {state: 'OK', sides: [{side: 'CE', trades: 3308, expectancy_rs: 55, certification: 'NOT_CERTIFIED',
    owner_go_live: {switch: 'OFF', certified: false, owner_approved: false}}]}};
const row = (family, side, net, grade, extra = {}) => ({family, side, key: `${family}-${side}`, kind: 'LONG_RUN', trades: 3308, expectancy_rs: net, t1_rate: 0.4126,
  certification: 'NOT_CERTIFIED', grade: {grade, basis: 'no plain-buying control for this idea type: graded on its own result after costs', missing: grade === 'NO EDGE' ? ['after-cost result above zero'] : []},
  horizon: {state: 'OK', label: 'SAME_DAY_PLAN_EXIT', sessions: 1}, examples: {wins: [], losses: []}, ...extra});
const FAMILIES = {tab: 'families', run: RUN, rebuilding: [], parts: {backtest: {state: 'OK'}, register: {state: 'OK'}, curves: {state: 'OK'}},
  families: {state: 'CURRENT', judged_exit: 'managed exit', basis: 'Modelled trades on the development sessions.',
    rows: [row('STAGED_BREAKDOWN', 'PE', -96.9, 'NO EDGE'), row('STAGED_BREAKOUT', 'CE', 55, 'SMALL EDGE', {register: REG,
      curve: [{month: '2026-09', trades: 2, net_rupees: 60}, {month: '2026-10', trades: 1, net_rupees: 25.5}],
      upper_bound: {state: 'UPPER_BOUND', text: 'Modelled option prices: an upper bound'}})],
    untested: [{family: 'INDEX_LEVELS', label: 'Index levels', stage: 'UNCALIBRATED', test_status: {why: 'no backtest of index levels yet'}}],
    drawer: {closest_to_certified: {state: 'OK', cells: [], current: false}, study_evidence: {state: 'OK', attempted_trials: 900, holdouts_spent: 2, years: []},
      stages: {types: [], rule: 'the ladder'}, owner_review: [{family: 'TRIAL_NIFTY_ORB60', label: 'NIFTY 60-minute opening range', why: 'proven on paper', step: 'Your review'}],
      sources: {paper_ledger: 'OK', research_ledger: 'UNAVAILABLE'}}}};
const CELLS = [{rule: 'OSC_CCI_100_STOCKS', line: 'day|long|TREND_UP', timeframe: 'day', side: 'long', market_type: 'TREND_UP', n: 3402, win_pct: 53.7,
  mean_net_pct: 1.022, tier: 'PROVEN', edge_over_control_pct: 0.31}, {rule: 'XO_EMA_9_21_INDEX', line: '15m|short|RANGE', timeframe: '15m', side: 'short',
  market_type: 'RANGE', n: 210, win_pct: 47.1, mean_net_pct: -0.05, tier: 'NO EDGE', edge_over_control_pct: null}];
const RESEARCH = {tab: 'research-rules', run: RUN, rebuilding: [], parts: {}, research_rules: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', session: '2026-11-06',
  minutes: 2.1, tries_counted: 2123, tier_basis: 'tiers', market_cells: CELLS, fired: [],
  rules: [{name: 'OSC_CCI_100_STOCKS', title: 'CCI(20): up through -100 (long)', state: 'OK', registered: '2026-11-08',
    tiers: {'day|long|TREND_UP': {tier: 'PROVEN', primary: {n: 3402, mean: 1.022, t: 4.38}, forward: {n: 0}, neighbours_positive: '2/2', reasons: [],
      graded_on: 'edge over control', control_mean_net_pct: 0.71, edge_over_control_pct: 0.31, edge_t: 3.2}}},
  {name: 'XO_EMA_9_21_INDEX', title: 'EMA 9 crosses EMA 21: index', state: 'WAITING_BUDGET', tiers: {}},
  {name: 'CONTROL_EVERY3_INDEX', title: 'No signal', state: 'WAITING_BUDGET', tiers: {}}]}};
const MINE = {tab: 'my-strategies', run: RUN, rebuilding: [], parts: {}, my_day: {session: null},
  my_strategies: {line: 'My strategy, not proven', strategies: [
    {id: 'b', name: 'Late day index calls', family: 'MY_B', enabled: true, grade: 'SMALL EDGE', direction: 'breakout', universe: 'index', timeframe_minutes: 15,
      average: 'EMA', fast: 9, slow: 20, evidence: 'owner method', backtest: {net_r: 0.09, trades: 630}, forward: null, today: 2},
    {id: 'a', name: 'Stock breakout EMA 45', family: 'MY_A', enabled: true, grade: 'NO EDGE', direction: 'breakout', universe: 'stock', timeframe_minutes: 45,
      average: 'EMA', fast: 9, slow: 20, evidence: 'tuned', backtest: {net_r: -0.025, trades: 10649}, forward: null, today: 0}]}};

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
// on screen (tooltips aside): no ticket number, no served code such as NO_EDGE, NOT_CERTIFIED, TREND_UP, WAITING_BUDGET
const CODES = /\bT-\d|\b[A-Z]{2,}_[A-Z0-9_]+\b/;

async function render(name) {
  F.views = {families: FAMILIES, run: FAMILIES, 'research-rules': RESEARCH, 'my-strategies': MINE};
  const {default: Page} = await import('../components/backtesting/BacktestPage.jsx');
  const {default: Families} = await import('../components/backtesting/FamiliesTab.jsx');
  const {default: Research} = await import('../components/backtesting/ResearchRulesTab.jsx');
  const {default: Mine} = await import('../components/backtesting/MyStrategiesTab.jsx');
  const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
  const V = {families: Families, research: Research, mine: Mine, page: Page}[name];
  return renderToStaticMarkup(<DrawerProvider><V /></DrawerProvider>);
}

describe('the families table: one row per family and side, graded, best grade first', () => {
  it('rows carry the grade word, trades, win %, the after-cost result and the last run; untested families come last', () => {
    const rows = familyRows(FAMILIES.families, RUN.backtest.finished_at);
    expect(rows.map(r => [r.name, r.badge.word, r.trades, r.win, r.result, r.lastRun])).toEqual([
      ['Staged breakout · CE', 'Small edge', '3,308', '41%', '+₹55', '8 Nov'],
      ['Staged breakdown · PE', 'No edge yet', '3,308', '41%', '−₹97', '8 Nov'],
      ['Index levels', 'Not tested', '—', '—', '—', '—']]);
    expect(gradeCounts(rows).map(c => `${c.label} ${c.value}`)).toEqual(['Proven 0', 'Small edge 1', 'No edge yet 1', 'Not tested 1']);
  });

  it('the page draws the table, the run line and the Details button; no code or ticket on screen', async () => {
    const html = await render('families');
    expect(F.keys.filter(k => /backtest-view/.test(k))).toEqual(['orchestrator/backtest-view/families']);   // ONE read
    expect(html).toContain('data-testid="families-table"');
    expect((html.match(/data-testid="family-row"/g) || []).length).toBe(3);
    expect(html).toContain('data-testid="backtest-details"');
    const visible = text(html);
    expect(visible).toContain('Done');
    expect(visible).toContain('Backtest 8 Nov 15:37 · Research rules 6 Nov');
    expect(visible).not.toMatch(CODES);
  });
});

describe('a family\'s detail: rules, equity curve, live against backtest', () => {
  it('the curve is the cumulative after-cost rupees by month; the gap compares backtest and live paper', () => {
    const [top] = familyRows(FAMILIES.families);
    const curve = curveOf(top.raw.curve, 'OK');
    expect(curve.points).toEqual([60, 85.5]);
    expect(curve.text).toBe('+₹86 over 3 trades, 2026-09 to 2026-10');
    expect(curveOf(null, 'BUILDING').text).toBe('Being built');
    expect(curveOf(null, 'UNAVAILABLE').text).toBe('Could not be read');
    expect(gapRows(top).map(g => [g.label, g.backtest, g.live])).toEqual([['Trades', '3,308', '42'], ['Win %', '41%', '55%'],
      ['A trade after costs', '+₹55', '+0.12 R']]);
  });

  it('draws grade, hold, the upper bound, the curve, the gap and the rules with the go-live state', async () => {
    const {default: FamilyDetail} = await import('../components/backtesting/FamilyDetail.jsx');
    const [top] = familyRows(FAMILIES.families);
    const html = renderToStaticMarkup(<FamilyDetail row={top} view={FAMILIES} />);
    const visible = text(html);
    for (const s of ['Small edge', 'Same day', 'Modelled option prices: an upper bound', '+₹86 over 3 trades', 'Live paper', 'Rules', 'CE go-live']) expect(visible).toContain(s);
    expect(html).toContain('data-testid="go-live-button"');   // the owner's button stays
    expect(visible).not.toMatch(CODES);
  });
});

describe('tonight\'s run and the parts that could not be read', () => {
  it('one status word and one line; an unreadable part says why', () => {
    expect(runLine(RUN, NOW)).toMatchObject({word: 'Done', tone: 'ok'});
    expect(runLine({...RUN, research: {...RUN.research, failed: 2}}, NOW)).toMatchObject({word: 'Check'});
    expect(unreadable({curves: {state: 'UNAVAILABLE', reason: 'no trades file'}, backtest: {state: 'OK'}}))
      .toEqual([{key: 'curves', label: 'Equity curves', reason: 'no trades file'}]);
  });

  it('a tab that could not be read says so with the reason', async () => {
    F.errors = {families: new Error('the service answered HTTP 503')};
    const html = await render('families');
    F.errors = {};
    expect(text(html)).toContain('Could not be read: the service answered HTTP 503');
  });
});

describe('research rules: by market type, graded over plain buying', () => {
  it('a market cell is a table row in words and numbers; no control says so', () => {
    const rows = marketCellRows(RESEARCH.research_rules);
    expect(rows.map(r => [r.name, r.badge.word, r.timeframe, r.side, r.market, r.trades, r.win, r.mean, r.edge])).toEqual([
      ['CCI(20) · stocks', 'Proven', 'Day', 'Long', 'Trending up', '3,402', '54%', '+1.02%', '+0.31%'],
      ['EMA 9 crosses EMA 21 · index', 'No edge yet', '15 min', 'Short', 'Range', '210', '47%', '−0.05%', 'No control']]);
    expect(ruleName('X_STOCKS', 'Flag: x')).toBe('Flag · stocks');
    expect(waitingCount(RESEARCH.research_rules)).toBe(1);   // a no-signal control is no rule
  });

  it('the tab is one read and shows the library, the market cells and fired today', async () => {
    F.keys = [];
    const html = await render('research');
    expect(F.keys.filter(k => /backtest-view/.test(k))).toEqual(['orchestrator/backtest-view/research-rules']);
    for (const id of ['library', 'market', 'fired']) expect(html).toContain(`data-card="${id}"`);
    expect((html.match(/data-testid="research-cell"/g) || []).length).toBe(2);
    expect(text(html)).not.toMatch(CODES);
  });
});

describe('My strategies keeps its cards and order', () => {
  it('the live setups with an edge come first, then the day, then the rest', async () => {
    F.keys = [];
    const html = await render('mine');
    expect(F.keys.filter(k => /backtest-view/.test(k))).toEqual(['orchestrator/backtest-view/my-strategies']);
    expect([...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1])).toEqual(['my-strategy-b', 'my-strategies-day', 'my-strategy-a']);
    expect(text(html)).not.toMatch(/\bT-\d|\b[A-Z]{2,}_[A-Z0-9_]+\b/);
  });

  it('a viewer is told it could not be read and why', async () => {
    F.errors = {'my-strategies': new Error("Only the owner's own browser can read My strategies.")};
    const html = await render('mine');
    F.errors = {};
    expect(text(html)).toContain("Could not be read: Only the owner's own browser can read My strategies.");
  });
});

describe('Test a day: the options alert lane block of the newest run', () => {
  const BLOCK = {state: 'RAN', result: 'FAIL', fail_reasons: ['2 expected triggers the lane missed'], expected: 9, reached: 7, missed: 2, refused: {QUOTE_STALE: 1},
    no_contract: 1, seen_late: 0, delay_s: {p50: 3, p95: 12, max: 20, n: 7, target: 5, hard: 10}, alerts_sent: 5, outside_window: 0, watchlist: 'read', delay_note: 'n'};
  it('counts as glance rows, one result word, the fail reasons in words', () => {
    const v = optionLaneModel(BLOCK);
    expect(v).toMatchObject({state: 'ok', result: 'Fail', tone: 'act', fails: ['2 expected triggers the lane missed']});
    expect(Object.fromEntries(v.rows.map(r => [r.label, r.value]))).toMatchObject({'Expected from the tape': '9', 'Reached the lane': '7',
      'Missed by the lane': '2', 'Refused by a check': '1', 'Delay p50 / p95': '3 / 12 s', 'Alerts sent': '5'});
    expect(v.rows.find(r => r.key === 'delay').level).toBe('watch');   // p95 past the hard limit
    expect(v.rows.find(r => r.key === 'refused').sentence).toBe('Refused: quote stale 1.');
    expect(optionLaneModel({state: 'NOT_RUN', fail_reasons: ['the run holds no lane decisions file']})).toMatchObject({state: 'na', result: 'Fail'});
    expect(optionLaneModel(null).state).toBe('none');
  });
});

describe('the Details drawer holds everything else', () => {
  it('owner review, closest to passing, how much was tried, stages, the unreadable sources and how to read', async () => {
    const {EvidenceSections} = await import('../components/backtesting/DetailsDrawer.jsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const html = renderToStaticMarkup(<DrawerProvider><EvidenceSections families={FAMILIES.families} /></DrawerProvider>);
    for (const id of ['details-owner-review', 'details-closest', 'details-study', 'details-stages', 'details-sources', 'details-how']) expect(html).toContain(`data-testid="${id}"`);
    const visible = text(html);
    expect(visible).toContain('NIFTY 60-minute opening range');
    expect(visible).toContain('Could not be read: research ledger');
    expect(html).toContain('Figures judge the managed exit, after costs.');
    expect(visible).not.toMatch(CODES);
  });
});

describe('the route passes only plain ids and names the tabs', () => {
  it('an unknown tab is Families; ?family= and ?card= keep only their plain form', async () => {
    const {default: BacktestingPage} = await import('../app/backtesting/page.jsx');
    const el = await BacktestingPage({searchParams: Promise.resolve({tab: 'alert-review', family: 'STAGED_BREAKOUT-CE', card: '<x>'})});
    expect(el.props).toEqual({tab: null, family: 'STAGED_BREAKOUT-CE', card: null});
    const ok = await BacktestingPage({searchParams: Promise.resolve({tab: 'research-rules', card: 'late-day-index-calls'})});
    expect(ok.props).toMatchObject({tab: 'research-rules', card: 'late-day-index-calls'});
  });

  it('the shell header names the five tabs and Paper, inside the header budget', async () => {
    const {PAGE_TABS} = await import('../components/shell/nav.js');
    expect(PAGE_TABS.backtest.map(t => t.label)).toEqual(['Idea types', 'My strategies', 'Rules', 'Test a day', 'Test a setup', 'Paper']);
  });
});
