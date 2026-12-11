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
const {myStrategiesCard} = await import('../components/backtesting/MyStrategyCards.jsx');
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

  it('the card lists only the rules with an edge', () => {
    const card = ruleFamiliesCard(mine);
    const html = renderToStaticMarkup(card.body);
    expect((html.match(/data-testid="research-rule"/g) || []).length).toBe(2);   // RSI and the flag
    expect(text(html)).not.toMatch(/CCI|Turtle|EMA 9/);
    expect(card).toMatchObject({urgency: 'watch', count: 2});
  });
});

describe('Research › Strategies key numbers and setups table', () => {
  const run = {data: {run: {backtest: {finished_at: '2026-11-14T16:30:00+05:30'}}}};

  it('the key numbers: live, live with an edge, paper only, last backtest', () => {
    expect(resultsSummary({strategies: STRATS, switchRows: SWITCH, research: RESEARCH, backtestFinished: 'x'}))
      .toMatchObject({live: 1, liveEdge: 1, ruleEdges: 2, rules: 10});
    const k = Object.fromEntries(summaryKpis({mine, run}).map(x => [x.id, x]));
    expect(k.live).toMatchObject({label: 'Live', value: '1'});
    expect(k.paper).toMatchObject({label: 'Paper only', value: '0'});
    expect(k.edge.state).toBe('ok');
    const ctl = [...SWITCH, {...rule('CONTROL_EVERY3_INDEX', 'No signal control', 'NO EDGE')}];
    expect(ruleGroups(ctl).map(g => g.id)).not.toContain('control');
  });

  it('setup rows carry their switch, no "From the settings file" line on the face', () => {
    const card = myStrategiesCard(mine);
    const html = renderToStaticMarkup(<DrawerProvider>{card.body}</DrawerProvider>);
    expect((html.match(/data-testid="my-strategy-row"/g) || []).length).toBe(2);
    expect((html.match(/data-testid="switch-toggle"/g) || []).length).toBe(1);
    expect(text(html.replace(/title="[^"]*"/g, ''))).not.toContain('From the settings file');
  });
});
