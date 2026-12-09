// T-3273 (owner 8 Nov 2026, Backtest rebuild): the Backtest page reads ONE prepared view per tab (GET /api/ideas/backtest/
// view/<tab>) and shows labels + numbers + one status word: Families (one table with the evidence grade), My strategies
// (the cards and their order), Research rules (by market type, the edge over plain buying), Test a day (with the options
// lane block), tonight's run in one header line and everything else in one Details drawer. A part the server could not
// read says "could not be read" with its reason. No ticket number or served ALL_CAPS code is on screen. Fails on the old
// code: the old page made three reads (families, stages, the register), had no grade, no equity curve and no run line.
// SIMULATED fixture reads, fixed clock, no pixels. T-3404 (owner 12 Nov 2026: "consolidate similar details into one"): the
// tabs are now two pages, Results (winning now, my strategies, idea types, the day, research rules) and Test; the old tab
// addresses redirect to their new page and card.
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
vi.mock('next/navigation', async (orig) => ({...(await orig()), redirect: url => { throw new Error(`REDIRECT ${url}`); }}));
vi.mock('@/components/ui', async (orig) => ({...(await orig()),
  PageLayout: ({cards = [], top}) => <div>{top}{cards.map(c => <section key={c.id} data-card={c.id}><h2>{c.title}</h2>{c.chip}
    {c.state === 'na' ? <p>{c.reason}</p> : c.body}{c.full}</section>)}</div>}));

import {curveOf, familyRows, gapRows, gradeCounts, partNotes, runLine} from '../components/backtesting/view-model.js';
import {pollMs} from '../components/backtesting/use-backtest-view.js';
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
  // T-3426: every setup and research rule in the server's order, each with its switch
  switch_list: [{key: 'MY_B', kind: 'strategy', name: 'Late day index calls', grade: 'SMALL EDGE', grade_word: 'Small edge', on: true,
    priority: {label: 'Priority · backtest edge', grade: 'SMALL EDGE', evidence: 'Small edge'}, reason: null,
    switch: {name: 'strategy.MY_B', value: true, set_at: null, set_by: null, previous: null}}],
  my_strategies: {line: 'My strategy, not proven', strategies: [
    {id: 'b', name: 'Late day index calls', family: 'MY_B', enabled: true, grade: 'SMALL EDGE', direction: 'breakout', universe: 'index', timeframe_minutes: 15,
      average: 'EMA', fast: 9, slow: 20, evidence: 'owner method', backtest: {net_r: 0.09, trades: 630}, forward: null, today: 2},
    {id: 'a', name: 'Stock breakout EMA 45', family: 'MY_A', enabled: true, grade: 'NO EDGE', direction: 'breakout', universe: 'stock', timeframe_minutes: 45,
      average: 'EMA', fast: 9, slow: 20, evidence: 'tuned', backtest: {net_r: -0.025, trades: 10649}, forward: null, today: 0}]}};

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
// on screen (tooltips aside): no ticket number, no served code such as NO_EDGE, NOT_CERTIFIED, TREND_UP, WAITING_BUDGET
const CODES = /\bT-\d|\b[A-Z]{2,}_[A-Z0-9_]+\b/;

async function render(name = 'results') {
  F.views = {families: FAMILIES, run: FAMILIES, 'research-rules': RESEARCH, 'my-strategies': MINE, notebook: NOTEBOOK, works: WORKS};
  const {default: Page} = await import('../components/backtesting/BacktestPage.jsx');
  const {default: Results} = await import('../components/backtesting/ResultsTab.jsx');
  const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
  const V = {results: Results, page: Page}[name];
  return renderToStaticMarkup(<DrawerProvider><V /></DrawerProvider>);
}
const cardIds = html => [...html.matchAll(/data-card="([^"]+)"/g)].map(m => m[1]);
const READS = ['orchestrator/backtest-view/families', 'orchestrator/backtest-view/my-strategies', 'orchestrator/backtest-view/research-rules',
  'orchestrator/backtest-view/notebook', 'orchestrator/backtest-view/works'];   // T-3774: the research notebook's own prepared read
// T-3774: the notebook tab's body (core/ideas/research_notebook.py), a library with one graded rule
const NOTEBOOK = {tab: 'notebook', run: RUN, rebuilding: [], parts: {}, notebook: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED', count: 1,
  counts: {'No edge yet': 1}, holdout: {reads: 0}, gaps: [], rows: [{key: 'CCI_20', title: 'CCI(20): oversold', source: 'Research library', grade: 'NO EDGE',
    grade_word: 'No edge yet', window: null, scope: '', timeframe: null, side: null, costs: null, trades: null, mean_net_pct: null,
    verdict: 'No edge found yet.', next_step: null, decay: null, search: 'cci'}]}};

// T-4333: the works tab's body (core/ideas/backtest_works.py): one working result and one that lost, no result passing every check
const WORKS_RISK = {state: 'OK', unit: 'average loss', mean_r: 0.3, r2_cumulative_r: 0.95, kelly: {full: 0.2, half: 0.1, quarter: 0.05, p05: 0.1, p95: 0.3, overbet_risk: false},
  monte_carlo: {block: {paths: 5000, trades: 250, p_loss: 0.01, p_ruin: 0, max_drawdown: {p95: 0.1}}}, doubling: {fixed: {p_drawdown_over_half: 0}, doubling_after_loss: {p_drawdown_over_half: 0.2}}};
const WORKS = {tab: 'works', run: RUN, rebuilding: [], parts: {works: {state: 'OK'}}, works: {state: 'OK', label: 'RESEARCH / PAPER / SIMULATED · NOT CERTIFIED', risk_basis: 'x', note: 'y',
  tiers: [{code: 'DEV_ONLY', words: 'Positive in development, not confirmed yet'}, {code: 'NO_EDGE', words: 'No edge found so far'}],
  counts: {results: 2, rules: 2, positive_in_development: 1, positive_with_t_2_or_more: 1, confirmed_positive: 0, passes_correction: 0, passes_correction_and_confirmed: 0},
  rows: [{key: 'XO|signal', kind: 'RULE_LINE', rank: 1, tier: 'DEV_ONLY', name: 'EMA 9 crosses EMA 21: index', line: 'signal', universe: 'NIFTY', frame: '5-minute bars', vehicle: 'Futures', grade: 'NO EDGE',
    grade_reasons: [], trials: 5, development: {n: 300, mean_net_pct: 0.1, t: 2.5, win_pct: 55, net_positive: true}, confirmation: {state: 'NONE', n: 0}, correction: {state: 'FAILS'}, risk: WORKS_RISK},
    {key: 'CCI|signal', kind: 'RULE_LINE', rank: 2, tier: 'NO_EDGE', name: 'CCI(20): oversold', line: 'signal', universe: 'NIFTY', frame: 'daily bars', vehicle: 'Futures', grade: 'NO EDGE',
      grade_reasons: [], trials: 5, development: {n: 300, mean_net_pct: -0.1, t: -2, win_pct: 45, net_positive: false}, confirmation: {state: 'NONE', n: 0}, correction: {state: 'FAILS'}, risk: {state: 'OK', unit: 'average loss'}}],
  used: []}};

describe('the families table: one row per family and side, graded, best grade first', () => {
  it('rows carry the grade word, trades, win %, the after-cost result and the last run; untested families come last', () => {
    const rows = familyRows(FAMILIES.families, RUN.backtest.finished_at);
    expect(rows.map(r => [r.name, r.badge.word, r.trades, r.win, r.result, r.lastRun])).toEqual([
      ['Staged breakout · CE', 'Small edge', '3,308', '41%', '+₹55', 'Sun 8 Nov'],
      ['Staged breakdown · PE', 'No edge', '3,308', '41%', '−₹97', 'Sun 8 Nov'],
      ['Index levels', 'Not tested', '—', '—', '—', '—']]);
    expect(gradeCounts(rows).map(c => `${c.label} ${c.value}`)).toEqual(['Proven 0', 'Small edge 1', 'No edge 1', 'Not tested 1']);
  });

  it('the page draws the table, the run line and the Details button; no code or ticket on screen', async () => {
    F.keys = [];
    const html = await render();
    expect(F.keys.filter(k => /backtest-view/.test(k))).toEqual(READS);   // one prepared read per part, no other
    expect(html).toContain('data-testid="families-table"');
    expect((html.match(/data-testid="family-row"/g) || []).length).toBe(2);   // UI spec RR7: the untested type is one line
    expect(html).toMatch(/title="Index levels">1 type not tested yet</);
    expect(html).toContain('data-testid="backtest-details"');
    const visible = text(html);
    expect(visible).toContain('Done');
    expect(visible).toContain('Backtest Sun 8 Nov 15:37 · rules last run Fri 6 Nov');   // UI spec RR8
    expect(visible).not.toMatch(CODES);
  });
});

// Live 12 Nov 2026 20:41 (T-3404): the stacked tables shared the class of the 12 px proportion bar (one line, overflow
// hidden), so My strategies, Idea types and Research cells drew as one clipped line. T-3380: checked on the drawn tables.
describe('T-3404 the stacked tables never take the 12 px bar class', () => {
  it('every backtest table the Results page draws is a stacked table, none carries the bar class', async () => {
    const html = await render();
    const tables = [...html.matchAll(/<table class="([^"]*)" data-testid="([^"]+)"/g)].map(([, cls, id]) => [id, cls.split(/\s+/)]);
    expect(tables.map(([id]) => id)).toEqual(expect.arrayContaining(['my-strategies-table']));
    // Idea types and the research cells are the shared DataTable now (components/ui: its own phone stacking)
    for (const id of ['families-table', 'research-cells']) expect(html).toMatch(new RegExp(`data-testid="${id}"><div class="[^"]*" data-ui="data-table" data-stack="phone"`));
    for (const [id, cls] of tables) {
      expect(cls.some(c => /stackTable/.test(c)), `${id}: ${cls}`).toBe(true);
      expect(cls.some(c => /(^|_)stack(_|$)/.test(c)), `${id}: ${cls}`).toBe(false);
    }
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
    expect(gapRows(top).map(g => [g.label, g.backtest, g.live])).toEqual([['Trades', '3,308', '42'], ['Hit target 1', '41%', '55%'],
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

describe('T-3547: the grade names the layer that earned it; modelled figures are estimates', () => {
  const certified = row('NIFTY_EMA44', 'CE', 140, 'PROVEN', {certification: 'CERTIFIED', certified_layer: 'REAL_OPTION', layers: ['MODELLED', 'REAL_OPTION'],
    modelled_trades: 3000, upper_bound: {state: 'UPPER_BOUND', text: 'Modelled option prices: an upper bound'},
    grade: {grade: 'PROVEN', basis: 'no plain-buying control for this idea type: graded on its own result after costs; certified on the real option prices holdout: passed every test including it',
      missing: [], source: 'own', layer: 'REAL_OPTION', layer_words: 'real option prices'}});
  const fams = {...FAMILIES.families, rows: [certified]};

  it('the detail names REAL_OPTION as the basis beside the grade and labels the mixed figures as estimates', async () => {
    const [r] = familyRows(fams);
    expect(r.earned).toEqual({layer: 'REAL_OPTION', text: 'certified on the real option prices holdout'});
    const {default: FamilyDetail} = await import('../components/backtesting/FamilyDetail.jsx');
    const html = renderToStaticMarkup(<FamilyDetail row={r} view={FAMILIES} />);
    expect(html).toContain('data-layer="REAL_OPTION"');
    const visible = text(html);
    expect(visible).toContain('Proven · certified on the real option prices holdout');
    expect(visible).toContain('+₹140 (estimate)');
    expect(visible).toContain('Estimates: 3,000 of 3,308 trades are on modelled option prices. Modelled option prices: an upper bound');
    expect(visible).not.toMatch(CODES);
  });

  it('the table says the layer beside the grade and "estimate, an upper bound" beside a modelled result', async () => {
    const {FamiliesTable} = await import('../components/backtesting/FamiliesTab.jsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={familyRows(fams)} view={FAMILIES} /></DrawerProvider>);
    expect(html).toMatch(/data-testid="family-grade-layer" data-layer="REAL_OPTION">certified on the real option prices holdout/);
    // T-3800: the estimate is a mark beside the result with one key line; the label column folds under the row ("+")
    expect(text(html)).toContain('* an estimate (counts modelled trades): an upper bound');
    expect(text(html)).toMatch(/\+₹140\*/);
  });
});

describe('tonight\'s run and the parts that could not be read', () => {
  it('one status word and one line; an unreadable part says why', () => {
    expect(runLine(RUN, NOW)).toMatchObject({word: 'Done', tone: 'ok'});
    expect(runLine({...RUN, research: {...RUN.research, failed: 2}}, NOW)).toMatchObject({word: 'Check'});
    expect(partNotes({curves: {state: 'UNAVAILABLE', reason: 'no trades file'}, backtest: {state: 'OK'}}))
      .toEqual([{key: 'curves', label: 'Equity curves', state: 'UNAVAILABLE', text: 'could not be read (no trades file)', reason: 'no trades file'}]);
  });

  it('T-3545: a stale, retrying or unavailable part says so in plain words, with its age and the next try', () => {
    const notes = partNotes({register: {state: 'STALE', age_s: 720, reason: 'OSError: disk gone', retry_in_s: 120},
      curves: {state: 'RETRYING', reason: 'OSError: busy'}, my_strategies: {state: 'UNAVAILABLE', reason: 'OSError: no file', retry_in_s: 60}});
    expect(notes.map(n => `${n.label}: ${n.text}`)).toEqual([
      'Rules and live results: last good build, 12 min old; the newer build failed (OSError: disk gone; tried again in 2 min)',
      'Equity curves: trying again now',
      'My strategies: could not be read (OSError: no file; tried again in 1 min)']);
    expect(curveOf(null, 'RETRYING').text).toBe('Trying again');
  });

  it('T-3545: the page keeps polling slowly while a part is stale or unavailable (old code: polling stopped)', () => {
    expect(pollMs({rebuilding: [], parts: {curves: {state: 'UNAVAILABLE', reason: 'x'}}})).toBe(60_000);
    expect(pollMs({rebuilding: [], parts: {register: {state: 'STALE', reason: 'x'}}})).toBe(60_000);
    expect(pollMs({rebuilding: [], parts: {curves: {state: 'RETRYING', reason: 'x'}}})).toBe(15_000);
    expect(pollMs({rebuilding: ['register'], parts: {}})).toBe(15_000);
    expect(pollMs({rebuilding: [], parts: {curves: {state: 'OK'}, register: {state: 'OK'}}})).toBe(false);
  });

  it('T-3545: the run line names a stale part and when it is tried again', async () => {
    const stale = {...FAMILIES, parts: {...FAMILIES.parts, curves: {state: 'STALE', age_s: 300, reason: 'OSError: busy', retry_in_s: 60}}};
    const {RunHeader} = await import('../components/backtesting/RunHeader.jsx');
    const {DrawerProvider} = await import('../components/ui/Drawer.tsx');
    const visible = text(renderToStaticMarkup(<DrawerProvider><RunHeader view={stale} /></DrawerProvider>));
    expect(visible).toContain('Equity curves: last good build, 5 min old; the newer build failed (OSError: busy; tried again in 1 min)');
  });

  it('a tab that could not be read says so with the reason', async () => {
    F.errors = {families: new Error('the service answered HTTP 503')};
    const html = await render();
    F.errors = {};
    expect(text(html)).toContain('Could not be read: the service answered HTTP 503');
  });
});

describe('research rules: by market type, graded over plain buying', () => {
  it('a market cell is a table row in words and numbers; no control says so', () => {
    const rows = marketCellRows(RESEARCH.research_rules);
    expect(rows.map(r => [r.name, r.badge.word, r.timeframe, r.side, r.market, r.trades, r.win, r.mean, r.edge])).toEqual([
      ['CCI(20) · stocks', 'Proven', 'Day', 'Long', 'Trending up', '3,402', '54%', '+1.02%', '+0.31%'],
      ['EMA 9 crosses EMA 21 · index', 'No edge', '15 min', 'Short', 'Range', '210', '47%', '−0.05%', 'No control']]);
    expect(ruleName('X_STOCKS', 'Flag: x')).toBe('Flag · stocks');
    // T-4290 (live review 20 Nov 2026: fifteen rows all 'My strategy (live)', the real name only in the hover): the part after the colon is printed
    const mine = marketCellRows({rules: [{name: 'MY_1', title: 'My strategy (live): BANKNIFTY breakdown, DEMA 10/21, 15 min'}],
      market_cells: [{rule: 'MY_1', line: 'a', timeframe: '15minute', side: 'SELL', market_type: 'range', n: 5}]});
    expect(mine[0].detail).toBe('BANKNIFTY breakdown, DEMA 10/21, 15 min');
    expect(marketCellRows({rules: [{name: 'X', title: 'No colon here'}], market_cells: [{rule: 'X', line: 'a'}]})[0].detail).toBe('');
    expect(waitingCount(RESEARCH.research_rules)).toBe(1);   // a no-signal control is no rule
  });

  it('T-3404: ONE card holds the library, fired today and the market cells (was three cards)', async () => {
    const html = await render();
    // T-3635: the rules by family are their own card; the library's night, fired today and market cells stay ONE card
    expect(cardIds(html).filter(id => /research|library|market|fired/.test(id))).toEqual(['research-families', 'research-rules', 'research-notebook']);
    expect((html.match(/data-testid="research-cell"/g) || []).length).toBe(2);
    const visible = text(html);
    for (const fact of ['Last night', 'Waiting', '1 rule ', 'Fired today', 'By market type', '2 scored', 'CCI(20) · stocks', 'Trending up']) expect(visible).toContain(fact);
    expect(visible).not.toMatch(CODES);
  });
  it('T-3404: no market cell yet says what will appear and when', async () => {
    const {researchFaceRows} = await import('../components/backtesting/ResearchRulesCard.jsx');
    const {researchRulesModel} = await import('../components/backtesting/research-rules.js');
    const body = {...RESEARCH.research_rules, market_cells: []};
    const row = researchFaceRows(researchRulesModel({research_rules: body}), body).find(r => r.key === 'rr-market');
    expect(row).toMatchObject({label: 'By market type', value: 'None scored yet'});
    expect(row.sentence).toMatch(/show here once a night's run scores them/);
  });
});

describe('Results: one card per kind of detail, act / watch / info first', () => {
  it('T-3404 / T-3635: summary, my strategies, winning now, rules by family, the day, idea types, research rules; every card has a title', async () => {
    const html = await render();
    expect(cardIds(html)).toEqual(['what-works', 'my-strategies', 'winning-now', 'research-families', 'my-strategies-day', 'families', 'other-scenarios', 'research-rules',
      'research-notebook']);   // UI spec RR5: the summary is the KPI strip; T-3774: the research notebook ends the page; T-4333: What works so far comes first
    expect((html.match(/<h2>[^<]+<\/h2>/g) || []).length).toBe(9);
  });

  it('T-3404: My strategies is one table, a row per setup (live with an edge first), with the facts the old cards showed', async () => {
    const html = await render();
    expect([...html.matchAll(/data-testid="my-strategy-row" data-family="([^"]+)"/g)].map(m => m[1])).toEqual(['MY_B', 'MY_A']);
    const visible = text(html);
    for (const fact of ['Late day index calls · 15 min', 'Small edge', 'No edge', 'Win rate', 'Success ratio', 'Profit factor', 'not enough sessions', 'Stock breakout EMA 45', '2 live · 1 with an edge'])
      expect(visible).toContain(fact);
    expect(visible).not.toMatch(CODES);
  });

  it('T-3404: a setup\'s drawer keeps every sentence the old card had behind its Details', async () => {
    const {StrategyDetail} = await import('../components/backtesting/MyStrategyCards.jsx');
    const s = MINE.my_strategies.strategies[0];
    const visible = text(renderToStaticMarkup(<StrategyDetail s={s} line={MINE.my_strategies.line} />));
    for (const fact of ['Live alerts on', 'Small edge', 'My strategy, not proven', 'EMA 9/20, 15 min breakout, on indexes.', 'Today: 2 ideas.', 'The research figure: +0.090 R on 630 trades.'])
      expect(visible).toContain(fact);
  });

  it('a viewer is told it could not be read and why', async () => {
    F.errors = {'my-strategies': new Error("Only the owner's own browser can read My strategies.")};
    const html = await render();
    F.errors = {};
    expect(text(html)).toContain("Could not be read: Only the owner's own browser can read My strategies.");
    expect(cardIds(html)).not.toContain('my-strategies-day');
  });
});

describe('Test a day: the options alert lane block of the newest run', () => {
  const BLOCK = {state: 'RAN', result: 'FAIL', fail_reasons: ['2 expected triggers the lane missed'], expected: 9, reached: 7, missed: 2, refused: {QUOTE_STALE: 1},
    no_contract: 1, seen_late: 0, delay_s: {p50: 3, p95: 12, max: 20, n: 7, target: 5, hard: 10}, alerts_sent: 5, outside_window: 0, watchlist: 'read', delay_note: 'n'};
  it('counts as glance rows, one result word, the fail reasons in words', () => {
    const v = optionLaneModel(BLOCK);
    expect(v).toMatchObject({state: 'ok', result: 'Lane check failed', tone: 'act', fails: ['2 expected triggers the lane missed']});   // UI spec RT5
    expect(v.resultTitle).toContain('7 of 9 expected triggers reached the lane');
    expect(Object.fromEntries(v.rows.map(r => [r.label, r.value]))).toMatchObject({'Expected': '9', 'Reached the lane': '7',
      'Missed by the lane': '2', 'Refused by a check': '1', 'Typical / slowest delay': '3 / 12 s', 'Alerts sent': '5'});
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

describe('the route passes only plain ids; the old tabs land on their new page and card', () => {
  it('an unknown tab is Results; ?family= and ?card= keep only their plain form; ?tab=test is Test', async () => {
    const {default: BacktestingPage} = await import('../app/research/page.jsx');
    const el = await BacktestingPage({searchParams: Promise.resolve({tab: 'alert-review', family: 'STAGED_BREAKOUT-CE', card: '<x>'})});
    expect(el.props).toEqual({tab: null, family: 'STAGED_BREAKOUT-CE', card: null});
    const ok = await BacktestingPage({searchParams: Promise.resolve({tab: 'test', card: 'late-day-index-calls'})});
    expect(ok.props).toMatchObject({tab: 'test', card: 'late-day-index-calls'});
  });

  it('T-3404: each old tab address redirects to its new home (page and card), keeping a plain ?card=', async () => {
    const {default: BacktestingPage} = await import('../app/research/page.jsx');
    const land = async params => BacktestingPage({searchParams: Promise.resolve(params)}).then(() => null, e => e.message);
    expect(await land({tab: 'my-strategies'})).toBe('REDIRECT /research#my-strategies');
    expect(await land({tab: 'research-rules'})).toBe('REDIRECT /research#research-rules');
    expect(await land({tab: 'test-day'})).toBe('REDIRECT /research?tab=test#test-day');
    expect(await land({tab: 'setup-test', card: 'stock-breakout-ema-45'})).toBe('REDIRECT /research?tab=test&card=stock-breakout-ema-45#setup');
    expect(await land({tab: 'setup-test', card: '<x>'})).toBe('REDIRECT /research?tab=test#setup');
  });

  it('T-3404: every landing card exists on its new page', async () => {
    const {OLD_TABS} = await import('../components/backtesting/backtest-routes.js');
    const html = await render();
    for (const old of Object.values(OLD_TABS).filter(o => !o.tab)) expect(cardIds(html)).toContain(old.at);
    expect(Object.values(OLD_TABS).filter(o => o.tab).map(o => o.at)).toEqual(['test-day', 'setup']);   // the Test cards' ids (t3404 test)
  });

  it('the shell header names the two pages and Paper', async () => {
    const {PAGE_TABS} = await import('../components/shell/nav.js');
    // UI refinement section 19: the new research pages are tabs after Paper
    expect(PAGE_TABS.research.map(t => t.label)).toEqual(['Results', 'Test', 'Paper', 'Simulations', 'Jump risk', 'Companies', 'Coverage']);
    expect(PAGE_TABS.research.map(t => t.href)).toEqual(['/research', '/research?tab=test', '/research?tab=paper',
      '/research?tab=simulations', '/research?tab=jump-risk', '/research?tab=companies', '/research?tab=coverage']);
  });
});
