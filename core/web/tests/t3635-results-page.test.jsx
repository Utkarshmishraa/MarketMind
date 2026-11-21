// @vitest-environment node
// T-3635 (owner 15 Nov 2026: "page looks worst"): Research › Results. Research rules grouped by family, one row per rule with
// its stocks and index lines as cells, fast variants nested under their base rule, the rules not graded yet as a count per
// group, the "no switch" sentence once per card (not per row), My strategies first as a compact table with its switch,
// a summary card with numbers, and the Idea types' estimate label as its own column. Fails on the old code: no
// research-groups / ResearchFamilies modules, a 'strategy-switches' card listing every rule, the estimate inside the result
// cell. SIMULATED rows shaped like GET /api/ideas/backtest/view/my-strategies and research-rules; behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

vi.mock('next/navigation', () => ({usePathname: () => '/research', useRouter: () => ({push: () => {}}),
  useSearchParams: () => new URLSearchParams('')}));
const {ruleGroups, resultsSummary, baseOf, splitName} = await import('../components/backtesting/research-groups.js');
const {ruleFamiliesCard, summaryKpis} = await import('../components/backtesting/ResearchFamilies.jsx');
const {resultsCards} = await import('../components/backtesting/ResultsTab.jsx');
const {FamiliesTable} = await import('../components/backtesting/FamiliesTab.jsx');
const {DrawerProvider} = await import('../components/ui/Drawer.tsx');

const WHY = 'Research only: a research rule never raises an alert, so there is nothing to switch on.';
const rule = (key, title, grade = null) => ({key, kind: 'rule', name: title, grade, grade_word: grade || 'Not graded', on: false, priority: null, switch: null, reason: WHY});
const RULES = [
  rule('OSC_RSI_30_70_INDEX', 'RSI(14) re-cross: NIFTY and BANKNIFTY', 'SMALL EDGE'),
  rule('OSC_RSI_30_70_STOCKS', 'RSI(14) re-cross: F&O stocks', 'NO EDGE'),
  rule('OSC_RSI7_30_70_FAST_INDEX', 'RSI(7) re-cross: fast, index', 'NO EDGE'),
  rule('OSC_RSI7_30_70_FAST_STOCKS', 'RSI(7) re-cross: fast, stocks'),
  rule('OSC_CCI_100_INDEX', 'CCI(20) cross of 100: index'),
  rule('OSC_CCI_100_STOCKS', 'CCI(20) cross of 100: stocks'),
  rule('XO_EMA_9_21_INDEX', 'EMA 9/21 cross: index', 'NO EDGE'),
  rule('XO_EMA_5_13_FAST_INDEX', 'EMA 5/13 cross: fast', 'NO EDGE'),
  rule('PUB_TURTLE_STOCKS', 'Turtle breakout: stocks'),
  rule('FLAG_POLE', 'Bull and bear flag: day candles', 'PROVEN'),
];
const STRATS = [{id: 'a', family: 'MY_A', name: 'Alpha setup', enabled: true, grade: 'SMALL EDGE', backtest: {net_r: 0.21, trades: 120}, forward: {trades: 3}, today: 1},
  {id: 'z', family: 'MY_Z', name: 'Zeta setup', enabled: false, grade: null, backtest: {}, forward: {}, today: 0}];
const SWITCH = [{key: 'MY_A', kind: 'strategy', name: 'Alpha setup', grade: 'SMALL EDGE', on: true, priority: null, switch: {name: 'strategy.MY_A', value: true, set_at: null}},
  ...RULES];
const RESEARCH = {state: 'OK', session: '2026-11-13', minutes: 42.5, rules: [
  {name: 'OSC_RSI_30_70_INDEX', tiers: {'5m|long': {tier: 'SMALL EDGE'}, '15m|long': {tier: 'NOT SCORED YET'}}},
  {name: 'FLAG_POLE', tiers: {bull: {tier: 'PROVEN'}, bear: {tier: 'NO EDGE'}}},
  {name: 'CONTROL_EVERY3_INDEX', tiers: {x: {tier: 'NO EDGE'}}}]};
const mine = {data: {my_strategies: {line: '', strategies: STRATS}, switch_list: SWITCH}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;|&#39;/g, "'").replace(/\s+/g, ' ').trim();

describe('T-3635 research rules by family', () => {
  it('splits a registry name and finds a fast variant\'s base', () => {
    expect(splitName('OSC_RSI7_30_70_FAST_STOCKS')).toEqual({base: 'OSC_RSI7_30_70', universe: 'stocks', fast: true});
    expect(splitName('FLAG_POLE')).toEqual({base: 'FLAG_POLE', universe: 'one', fast: false});
    expect(baseOf('OSC_RSI7_30_70', ['OSC_RSI_30_70', 'OSC_RSI_50'])).toBe('OSC_RSI_30_70');
    expect(baseOf('XO_EMA_5_13', ['XO_EMA_9_21', 'XO_SMA_50_200'])).toBe('XO_EMA_9_21');
    expect(baseOf('XO_HMA_5_13', ['XO_EMA_9_21'])).toBeNull();
  });

  it('groups by family, one row per rule with stocks and index cells, fast nested, not graded only counted', () => {
    const groups = ruleGroups(SWITCH);
    expect(groups.map(g => g.id)).toEqual(['osc', 'xo', 'pattern', 'pub']);
    const osc = groups[0];
    expect(osc).toMatchObject({total: 2, waiting: 1, edges: 1});
    expect(osc.rules).toHaveLength(1);
    expect(osc.rules[0]).toMatchObject({key: 'OSC_RSI_30_70', name: 'RSI(14) re-cross'});
    expect(osc.rules[0].cells.index.grade).toBe('SMALL EDGE');
    expect(osc.rules[0].cells.stocks.grade).toBe('NO EDGE');
    expect(osc.rules[0].fast.map(f => f.key)).toEqual(['OSC_RSI7_30_70_FAST']);
    expect(groups[1].rules[0].fast).toHaveLength(1);                       // XO_EMA_5_13 fast under EMA 9/21
    expect(groups.find(g => g.id === 'pub')).toMatchObject({total: 1, waiting: 1, rules: []});
  });

  it('the card says why there is no switch once, and folds the ungraded into "N not scored yet"', () => {
    const card = ruleFamiliesCard(mine);
    const html = renderToStaticMarkup(card.body);
    expect(html.split('never raises an alert').length - 1).toBe(1);
    expect((html.match(/data-testid="research-rule"/g) || []).length).toBe(3);   // RSI, EMA, flag: not CCI, not Turtle
    expect((html.match(/data-testid="research-rule-fast"/g) || []).length).toBe(2);
    expect(text(html)).toContain('1 not scored yet');
    expect(text(html)).not.toMatch(/CCI|Turtle/);
    expect(html).toMatch(/data-group="osc" open/);                              // a group with an edge opens; one without stays shut
    expect(html).not.toMatch(/data-group="xo" open/);
    expect(card).toMatchObject({urgency: 'watch', count: 5});
  });
});

describe('T-3635 Results page order, summary and My strategies table', () => {
  const families = {data: {run: {backtest: {finished_at: '2026-11-14T16:30:00+05:30'}}, families: {rows: []}}, isPending: false};
  const research = {data: {research_rules: RESEARCH}};

  it('the summary is the KPI strip, then My strategies first; no list of every setup and rule', () => {
    const {cards, kpis} = resultsCards({families, mine, research, lane: {body: null}});
    const ids = cards.map(c => c.id);
    expect(ids[0]).toBe('my-strategies');
    expect(kpis.map(k => k.id)).toEqual(['live', 'edge', 'rules', 'lines', 'night', 'backtest']);
    expect(ids).toContain('research-families');
    expect(ids).not.toContain('strategy-switches');
  });

  it('the summary counts live setups, edges and lines scored from the server rows', () => {
    expect(resultsSummary({strategies: STRATS, switchRows: SWITCH, research: RESEARCH, backtestFinished: 'x'}))
      .toMatchObject({live: 1, liveEdge: 1, linesScored: 3, lines: 4, ruleEdges: 2, rules: 10, researchNight: '2026-11-13'});
    const k = Object.fromEntries(summaryKpis({mine, research, families}).map(x => [x.id, x]));
    expect(k.live).toMatchObject({label: 'My strategies live', value: '1'});
    expect(k.lines).toMatchObject({label: 'Research lines scored', value: '3 of 4'});
    // T-3800: a no-signal control is no rule (never counted), and the lines scored are the nightly run's own coverage figure
    const ctl = [...SWITCH, {...rule('CONTROL_EVERY3_INDEX', 'No signal control', 'NO EDGE')}];
    expect(resultsSummary({strategies: STRATS, switchRows: ctl, research: {...RESEARCH, coverage: {lines_scored: 265, lines_registered: 5479}}}))
      .toMatchObject({rules: 10, linesScored: 265, lines: 5479});
    expect(ruleGroups(ctl).map(g => g.id)).not.toContain('control');
    expect(k.edge.state).toBe('ok');
  });

  it('My strategies rows carry their Monitoring switch, no "From the settings file" line on the face', () => {
    const card = resultsCards({families, mine, research, lane: {body: null}}).cards.find(c => c.id === 'my-strategies');
    const html = renderToStaticMarkup(<DrawerProvider>{card.body}</DrawerProvider>);
    expect((html.match(/data-testid="my-strategy-row"/g) || []).length).toBe(2);
    expect((html.match(/data-testid="switch-toggle"/g) || []).length).toBe(1);
    expect(text(html.replace(/title="[^"]*"/g, ''))).not.toContain('From the settings file');
  });

  it('T-4313: a modelled profit beside 0% hit target 1 is explained in the key line, and only then', () => {
    const row = {key: 'F-L', name: 'Fam', grade: 'NO EDGE', badge: {word: 'No edge yet', tone: 'act'}, why: '', missing: [], earned: null,
      estimate: true, trades: '354', win: '0 %', result: '+₹587', tone: 'gain', lastRun: 'Fri 13 Nov', raw: {t1_rate: 0}};
    const key = rows => text(renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={rows} view={null} /></DrawerProvider>));
    expect(key([row])).toContain('A profit beside 0% hit target 1 comes from modelled exit prices');
    expect(key([{...row, raw: {t1_rate: 0.4}}])).not.toContain('A profit beside 0% hit target 1');
  });

  it('Idea types: an estimate is marked beside its result, with one key line; its label is a column of its own under the row', () => {
    const row = {key: 'F-L', name: 'Fam', grade: 'NO EDGE', badge: {word: 'No edge yet', tone: 'act'}, why: '', missing: [], earned: null,
      estimate: true, trades: '10', win: '20 %', result: '+0.1 R', tone: 'gain', lastRun: 'Fri 13 Nov'};
    const face = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={[row]} view={null} /></DrawerProvider>);
    expect(face).toContain('+0.1 R*');   // T-3800: the label folds under the row; the mark and its key stay on the face
    expect(face).toContain('data-testid="families-estimate-key"');
    const html = renderToStaticMarkup(<DrawerProvider><FamiliesTable rows={[row]} view={null} face={[]} /></DrawerProvider>);
    // T-3793: the shared table keeps each cell's value in one block (div) so a stacked phone row stays label | value
    expect(html).toMatch(/<td data-label="Label"><div class="[^"]*cellValue[^"]*"><span[^>]*data-testid="family-estimate"[^>]*>estimate, an upper bound<\/span><\/div><\/td>/);
  });
});
