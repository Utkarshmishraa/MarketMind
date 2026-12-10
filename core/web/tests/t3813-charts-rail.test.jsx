// T-3813 (owner 17 Nov 2026: "verify content on ui ... weird wording"; the lead's pass before the open): the Charts side
// list printed every one of the 4,105 research signals of 16 Nov as its own row ("360ONE Down" dozens of times) under
// the raw rule text ("Retune: MACD(12,26,9) signal cross; F&O stocks, sample 1 in 4 ..."), titled "fired today" the
// morning after. Now: one row per rule x name x side with its signal count, grouped under the rule's plain name with a
// count, a page of rows at a time, and a note saying they are the last session's research signals, not alerts. The page
// has a <main> landmark. Fails on the old code: 4,105 rows, the raw title as heading, no page, no <main>. Every payload is
// SIMULATED; no clock is read.
import {afterAll, beforeAll, describe, expect, it} from 'vitest';
import {act} from 'react';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {installMiniDom} from './support/mini-dom.js';
import {ChartRail, RAIL_PAGE} from '../components/chart/ChartRail.jsx';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {chartNow, deriveChart} from '../components/chart/derive.js';
import {chartKpis} from '../components/chart/chart-kpis.js';
import {resolveView} from '../components/chart/model.js';
import {firedRows, plainRuleName, researchFiredSection} from '../lib/chart-evening-lists.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {configContext} from './support/config-context.js';

const MACD = 'Retune: MACD(12,26,9) signal cross; F&O stocks, sample 1 in 4 F&O stocks; 5-60 min and day candles x stop none / 1 / 2 ATR x hold 5 / 10 / 20 candles, by market type';
const BEAR = 'Options lane bearish PE scenarios in a NIFTY downtrend: S1 trend day, S3 breakdown (direct / retest / failed upside), with a trend-down filter';
const MINE = 'My strategy (live): Stock breakout, DEMA 9/20, 45 min';
const sig = (rule, title, symbol, side, line, level) => ({label: 'RESEARCH', rule, title, symbol, side, line, level, tier: 'NO EDGE', n: 900,
  mean_net_pct: -0.01, t: -0.5, signal_day: '2026-11-16'});
// 40 stocks x 2 sides x 6 lines (timeframes x stops) = 480 MACD signals, as the live list repeats one name per line
const STOCKS = Array.from({length: 40}, (_, i) => `STOCK${String(i).padStart(2, '0')}`);
const FIRED = [
  ...STOCKS.flatMap(s => ['long', 'short'].flatMap(side => ['5m|stop none', '5m|stop 1', '5m|stop 2', '15m|stop none', '15m|stop 1', 'day|stop none']
    .map((line, i) => sig('RETUNE_OSC_MACD_SIGNAL_STOCKS', MACD, s, side, line, 100 + i)))),
  sig('BEARISH_LANE_PE_SCENARIOS', BEAR, 'NIFTY 50', 'short', 'S3_DIRECT', 25210),
  sig('BEARISH_LANE_PE_SCENARIOS', BEAR, 'NIFTY 50', 'short', 'S3_RETEST', 25207.3),
  sig('MY_STOCK_BREAKOUT_EMA_45', MINE, 'TCS', 'long', 'signal', 4120.5),
];
const LOOP = {research_rules: {state: 'OK', session: '2026-11-16', label: 'RESEARCH · NOT CERTIFIED · a long paragraph', fired: FIRED, rules: []}};

describe('T-3813 Charts rail: research signals grouped, counted and paged', () => {
  it('a rule\'s plain name drops its settings; the full title stays for the tooltip', () => {
    expect(plainRuleName(MACD)).toBe('MACD(12,26,9) signal cross (new settings searched)');
    expect(plainRuleName(BEAR)).toBe('Options lane bearish PE scenarios in a NIFTY downtrend');
    expect(plainRuleName(MINE)).toBe('My strategy: Stock breakout, DEMA 9/20, 45 min');
    expect(plainRuleName('', 'SOME_RULE')).toBe('SOME_RULE');
  });

  it('a saved strategy is named in words, not by its file name; build asides are dropped', () => {
    expect(plainRuleName('Retune (live My strategy banknifty-trend-calls-same-day): its own candle length x MA base')).toBe('banknifty trend calls same day (new settings searched)');
    expect(plainRuleName('Retune (research-status My strategy owner-p1-index-calls-late): x')).toBe('owner p1 index calls late (new settings searched)');
    expect(plainRuleName("Equity breakout, live signals, cash delivery buy (the family's own cost): baseline for BREAKOUT_FUT")).toBe('Equity breakout, live signals, cash delivery buy');
    expect(plainRuleName('MACD(12,26,9) signal cross with ADX(14) 25 or more (the ADX filter on the existing MACD row); out at the opposite cross')).toBe('MACD(12,26,9) signal cross with ADX(14) 25 or more');
    expect(plainRuleName('Sideways-day filter: EMA 9/20 cross, 30 min breakout (live My strategy): all signals / none')).toBe('Sideways-day filter on EMA 9/20 cross, 30 min breakout');
  });

  it('one row per rule x name with its signal count; the small groups first', () => {
    const rows = firedRows(FIRED);
    expect(rows).toHaveLength(40 + 1 + 1);   // not 483
    expect(rows.slice(0, 2).map(r => [r.group, r.label, r.sub])).toEqual([
      ['My strategy: Stock breakout, DEMA 9/20, 45 min', 'TCS · long', 'level 4,120.50 · 1 signal · No edge on past data'],
      ['Options lane bearish PE scenarios in a NIFTY downtrend', 'NIFTY 50 · short', 'levels 25,207.30 to 25,210.00 · 2 signals · No edge on past data'],
    ]);
    const macd = rows.filter(r => r.group === 'MACD(12,26,9) signal cross (new settings searched)');
    expect(macd).toHaveLength(40);
    expect(macd[0]).toMatchObject({groupRows: 40, groupSignals: 480, groupTitle: MACD, sub: 'levels 100.00 to 105.00 · 12 signals · no direction from this rule · No edge on past data'});   // T-4311 item 4
    expect(new Set(rows.map(r => r.key)).size).toBe(rows.length);
  });

  it('T-4311 item 4: a name that fired both ways in one rule is one row; a one-way name keeps its side', () => {
    const both = firedRows([sig('R', 'Retune: X', 'ABC', 'long', 'l', 10), sig('R', 'Retune: X', 'ABC', 'short', 'l', 9), sig('R', 'Retune: X', 'DEF', 'long', 'l', 5)]);
    expect(both).toHaveLength(2);
    const by = Object.fromEntries(both.map(r => [r.key, r]));
    expect(by['fired:R:ABC'].label).toBe('ABC · both ways');
    expect(by['fired:R:ABC'].sub).toContain('no direction from this rule');
    expect(by['fired:R:DEF'].sub).not.toContain('direction');
  });

  it('the section says whose session the signals are and that they are not alerts', () => {
    expect(researchFiredSection(LOOP, {today: '2026-11-17'})).toMatchObject({title: 'Research signals',
      note: 'Last session\'s research signals (Mon 16 Nov) · research only, not alerts'});
    expect(researchFiredSection(LOOP, {today: '2026-11-16'}).note).toBe('Today\'s research signals (Mon 16 Nov) · research only, not alerts');
  });

  it('the rail heads each group once with its count and shows a page of rows, with a button for the next page', () => {
    const sec = researchFiredSection(LOOP, {today: '2026-11-17'});
    const html = renderToStaticMarkup(<ChartRail sections={[sec]} selectedKey="" onSelect={() => {}} onAddCurrentToWatch={() => {}} onRemoveFromWatch={() => {}} />);
    expect(html).toContain('MACD(12,26,9) signal cross (new settings searched) · 40 names, 480 signals');
    expect(html).toContain('Options lane bearish PE scenarios in a NIFTY downtrend · 1 name, 2 signals');
    expect(html.replace(/<[^>]*>/g, ' ')).not.toMatch(/Retune:|sample 1 in 4/);   // the raw rule text is only a tooltip (title attribute)
    expect(html.match(/STOCK\d\d/g)).toHaveLength(RAIL_PAGE);
    expect(html).toContain(`Show ${RAIL_PAGE} more of ${40 - RAIL_PAGE}`);
    expect(html.length).toBeLessThan(20_000);
  });

  it('an empty list shows no 0 count', () => {
    const html = renderToStaticMarkup(<ChartRail sections={[{id: 'next-up', title: 'Next up (in session)', open: true, items: [], note: '',
      empty: 'Fills in session: names near their level at each 5-minute close'}]} selectedKey="" onSelect={() => {}} />);
    expect(html).toContain('Fills in session');
    expect(html).not.toMatch(/<span>0<\/span>/);
  });
});

describe('T-3813 Charts rail: Show more pages through a group', () => {
  let createRoot;
  beforeAll(async () => { installMiniDom(); globalThis.IS_REACT_ACT_ENVIRONMENT = true; ({createRoot} = await import('react-dom/client')); });
  afterAll(() => { delete globalThis.IS_REACT_ACT_ENVIRONMENT; });
  const reactProps = el => el[Object.keys(el).find(k => k.startsWith('__reactProps$'))];

  it('each press shows the next page of that group only', async () => {
    const box = document.createElement('div');
    const root = createRoot(box);
    const sec = researchFiredSection(LOOP, {today: '2026-11-17'});
    act(() => root.render(<ChartRail sections={[sec]} selectedKey="" onSelect={() => {}} onAddCurrentToWatch={() => {}} onRemoveFromWatch={() => {}} />));
    const count = () => (box.textContent.match(/STOCK\d\d/g) || []).length;
    expect(count()).toBe(RAIL_PAGE);
    await act(async () => { reactProps(box.querySelector('[data-testid="rail-more"]')).onClick(); });
    expect(count()).toBe(2 * RAIL_PAGE);
    expect(box.textContent).toContain(`Show ${RAIL_PAGE} more of ${40 - 2 * RAIL_PAGE}`);
    act(() => root.unmount());
  });
});

describe('T-3813 Charts prices say what they are with the market closed', () => {
  // 16 Nov's last two 5-minute NIFTY candles as served: 15:20 flat at 25,220.05, 15:25 closing at the session close 25,291.10
  const at = hm => Math.floor(Date.parse(`2026-11-16T${hm}:00+05:30`) / 1000);
  const closedBars = [{time: at('09:15'), open: 25276, high: 25330, low: 25180, close: 25300},
    {time: at('15:20'), open: 25220.05, high: 25220.05, low: 25220.05, close: 25220.05}, {time: at('15:25'), open: 25220.05, high: 25291.1, low: 25220.05, close: 25291.1}];
  const tick = {symbol: 'NIFTY', exchange: 'NSE', ltp: 25220.05, received: at('15:20'), at: at('15:20'), connected: true};

  it('the last candle\'s close wins over the stream\'s last tick when the market is closed', () => {
    const base = {lastPrice: 25291.1, age: {tone: 'CLOSED', text: 'CLOSED'}};
    expect(chartNow(base, {nowSec: Math.floor(Date.parse('2026-11-17T08:28:00+05:30') / 1000), liveTick: tick, symbol: 'NIFTY', exchange: ''}).lastPrice).toBe(25291.1);
    // no candle yet: the tick is still used
    expect(chartNow({...base, lastPrice: null}, {nowSec: at('15:40'), liveTick: tick, symbol: 'NIFTY', exchange: ''}).lastPrice).toBe(25220.05);
  });

  it('the price tile is the last price with its day; the move tile says it is the last session\'s; no "high − low" filler', () => {
    const d = {lastPrice: 25291.1, age: {tone: 'CLOSED', text: 'CLOSED'}, closed: closedBars, indexSeries: true, lines: []};
    const k = Object.fromEntries(chartKpis({d, view: {}, staleSeconds: 60}).map(x => [x.id, x]));
    expect(k.price).toMatchObject({label: 'Last price', value: '25,291.10', change: 'close of Mon 16 Nov'});
    expect(k.price.detail).toMatch(/^Market closed: the close of the last candle of Mon 16 Nov\. The header strip shows the exchange's official closing price/);
    // T-4280: the label is never cut to 'Last session' beside the header's change on the previous close: it always says 'From the open', the day is the unit
    expect(k.change).toMatchObject({label: 'From the open', unit: 'Mon 16 Nov', value: '+0.06 %'});
    expect(k.range.change).toBeUndefined();
    expect(JSON.stringify(k)).not.toMatch(/high − low/);
    const live = Object.fromEntries(chartKpis({d: {...d, age: {tone: 'LIVE', text: 'LIVE'}}, view: {}, staleSeconds: 60}).map(x => [x.id, x]));
    expect(live.price.label).toBe('Price now');
    expect(live.change.label).toBe('From the open');
  });
});

describe('T-3813 Charts page landmark', () => {
  it('the page is a <main> landmark like every other page', () => {
    const {schedule, calendar, staleSeconds} = configContext();
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const d = deriveChart({payload: {symbol: 'NIFTY', candles: [], source: 'kite', levels: {}, is_index: true}, timeframe: '5minute',
      nowSec: Math.floor(Date.parse('2026-11-17T08:00:00+05:30') / 1000), config: {schedule, calendar, staleSeconds, rules: {}}, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
    const noop = () => {};
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={[]} selectedKey="" range="1D"
      timeframe="5minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false}
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
      onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={Date.parse('2026-11-17T08:00:00+05:30')} staleSeconds={60} /></QueryClientProvider>);
    client.clear();
    expect(html).toMatch(/^<main class="ui-page [^"]*" data-ui-page="Charts"/);
  });
});
