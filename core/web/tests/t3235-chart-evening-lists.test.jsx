// T-3235 (owner 8 Nov 2026: "do we have the watchlist that we get from backtest available on the charts page for quick
// review like other cards? no extra information which is already available on the dashboard"): the Charts rail lists
// "Tonight's list" (the premarket plan's tomorrow watchlist) and "Research rules fired today" (the research-loop read's
// `research_rules` block) right after Manual watch; each row is the name, its side, its level and one mark, and a click
// opens that name's chart. Fails on the old code: the rail had no such sections (components/chart/evening-lists.js did not
// exist) and a list row had no way to open its chart. Every payload is SIMULATED; no clock is read.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {LiveChartView} from '../components/chart/LiveChartView.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {railModel, railSelection, resolveView} from '../components/chart/model.js';
import {RESEARCH_FIRED_ID, TONIGHT_ID, researchFiredSection, tonightSection, withEveningLists} from '../components/chart/evening-lists.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {configContext} from './support/config-context.js';

const PLAN = {tomorrow_watchlist: {state: 'UPCOMING', label: 'RESEARCH', title: 'Tomorrow\'s watchlist', target_session: '2026-11-09',
  heading: 'For Mon 9 Nov, from Fri 6 Nov\'s close: 3 picks', picks: [
    {symbol: 'M&M', segment: 'STOCK', against_market: false, plain: {direction: 'CE, bullish', why: 'closed above the previous day\'s high',
      stretch: '6.1 % above its 20-day average', record: 'Backtest: 715 modelled trades'},
    types: [{family: 'INTRADAY_BREAKOUT', kind: 'OPTION', side: 'BUY', level: 3287.2}, {family: 'PDH', kind: 'OPTION', side: 'BUY', level: 3301}]},
    {symbol: 'INFY', segment: 'STOCK', against_market: true, plain: {direction: 'PE, bearish'},
      types: [{family: 'INTRADAY_BREAKDOWN', kind: 'OPTION', side: 'BUY', level: 1450.55}]},
    {symbol: 'NIFTY', segment: 'INDEX', against_market: false, direction_note: 'mixed day', plain: {direction: 'CE or PE, could go either way'},
      types: [{family: 'INTRADAY_BREAKOUT', kind: 'OPTION', side: 'BUY', level: 25480}, {family: 'INTRADAY_BREAKDOWN', kind: 'OPTION', side: 'BUY', level: 25210.4}]},
  ]}};
const LOOP = {status: 'OK', research_rules: {state: 'OK', label: 'RESEARCH · NOT CERTIFIED · paper, not advice. A long paragraph.', session: '2026-11-06',
  rules: [], fired: [
    {label: 'RESEARCH', rule: 'BULL_FLAG', title: 'Bull and bear flags', symbol: 'TCS', line: 'bull', side: 'long', level: 4120.5, stop: 4080,
      target: 4200, tier: 'SMALL EDGE', n: 312, mean_net_pct: 0.18, t: 2.4, signal_day: '2026-11-06'},
    {label: 'RESEARCH', rule: 'ORB_GROWW_NIFTY', title: 'NIFTY opening range', symbol: 'NIFTY 50', line: 'REVERSAL|60', side: 'short', level: 24310.5,
      tier: 'NO EDGE', n: 80, mean_net_pct: -0.02, t: -0.3, signal_day: '2026-11-06'},
  ]}};
const WATCH = {id: 'manual-watch', title: 'Manual watch', open: true, empty: 'No charts saved yet.', items: []};
const rail = () => [{id: 'desk-active', lane: 'active', title: 'My trades', open: true, empty: 'No open trades.', items: []}, WATCH,
  {id: 'desk-decide', lane: 'decide', title: 'Ready to take', open: true, empty: 'Nothing ready.', items: []}];

describe('T-3235 Charts rail: tonight\'s list and the research rules fired today', () => {
  it('both sections follow Manual watch, in that order, with name · side and level · mark rows only', () => {
    const all = withEveningLists(rail(), {plan: PLAN, loop: LOOP});
    expect(all.map(s => s.id)).toEqual(['desk-active', 'manual-watch', TONIGHT_ID, RESEARCH_FIRED_ID, 'desk-decide']);
    const [tonight, fired] = [all[2], all[3]];
    expect(tonight.title).toBe('Tonight\'s list');
    expect(tonight.items.map(r => [r.label, r.sub])).toEqual([
      ['M&M · CE', 'level 3,287.20'],
      ['INFY · PE', 'level 1,450.55 · against the market'],
      ['NIFTY · both ways', 'levels 25,480.00 / 25,210.40'],
    ]);
    // no reasons, backtest / paper text or stretch line on the rail (they stay on the Dashboard)
    expect(JSON.stringify(tonight)).not.toMatch(/previous day|Backtest|average/);
    expect(tonight.note).toBe('RESEARCH · For Mon 9 Nov, from Fri 6 Nov\'s close: 3 picks');
    expect(fired.title).toBe('Research rules fired today');
    expect(fired.items.map(r => [r.label, r.sub])).toEqual([
      ['TCS · long', 'level 4,120.50 · Bull and bear flags · Small edge'],
      ['NIFTY 50 · short', 'level 24,310.50 · NIFTY opening range · No edge'],
    ]);
    expect(fired.note).toBe('RESEARCH · signals of Fri 6 Nov');
    expect(JSON.stringify(fired)).not.toMatch(/a trade after costs|paragraph/);
  });

  it('a row click asks for that name\'s chart: a stock on its stock chart, an index name on its index chart', () => {
    const [tonight, fired] = withEveningLists(rail(), {plan: PLAN, loop: LOOP}).slice(2, 4);
    expect(railSelection(tonight.items[0])).toEqual({kind: 'stock', symbol: 'M&M', label: 'M&M', key: 'tonight:M&M'});
    expect(railSelection(tonight.items[2])).toMatchObject({kind: 'index', symbol: 'NIFTY'});
    expect(railSelection(fired.items[0])).toMatchObject({kind: 'stock', symbol: 'TCS'});
    expect(railSelection(fired.items[1])).toMatchObject({kind: 'index', symbol: 'NIFTY'});
    // the rows already on the rail open as before
    expect(railSelection({kind: 'desk', key: 'desk:X', symbol: 'sbin', label: 'SBIN'})).toMatchObject({kind: 'stock', symbol: 'SBIN'});
    expect(railSelection({kind: 'desk', key: 'desk:Y'})).toBeNull();
  });

  it('empty and not-built states say so in plain words', () => {
    expect(tonightSection(undefined).empty).toBe('Reading tonight\'s list…');
    expect(tonightSection(undefined, {error: true}).empty).toBe('Tonight\'s list could not be read');
    expect(tonightSection({tomorrow_watchlist: {state: 'NONE', picks: [], target_session: null}})).toMatchObject({items: [], empty: 'List built after the close'});
    expect(researchFiredSection({research_rules: {state: 'UNAVAILABLE', reason: 'not run'}})).toMatchObject({items: [], empty: 'List built after the close'});
    expect(researchFiredSection({status: 'OK'})).toMatchObject({items: [], empty: 'List built after the close'});
    expect(researchFiredSection(undefined, {error: true}).empty).toBe('Research rules could not be read');
    const none = researchFiredSection({research_rules: {...LOOP.research_rules, fired: []}});
    expect(none).toMatchObject({items: [], empty: 'No rule fired today', note: 'RESEARCH · signals of Fri 6 Nov'});
  });

  it('a list past its session is shown labelled with that session, not as tonight\'s', () => {
    const past = tonightSection({tomorrow_watchlist: {...PLAN.tomorrow_watchlist, state: 'PAST', title: 'Last watchlist',
      heading: 'For Fri 6 Nov, from Thu 5 Nov\'s close: 3 picks'}});
    expect(past.note).toBe('RESEARCH · Last watchlist · For Fri 6 Nov, from Thu 5 Nov\'s close: 3 picks');
    expect(past.items).toHaveLength(3);
  });

  it('the rail draws both sections after Manual watch with their rows, note and empty line', () => {
    const {schedule, calendar, staleSeconds} = configContext();
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const d = deriveChart({payload: {symbol: 'NIFTY', candles: [], source: 'kite', levels: {}, is_index: true}, timeframe: '5minute',
      nowSec: Math.floor(Date.parse('2026-11-08T05:00:00+05:30') / 1000), config: {schedule, calendar, staleSeconds, rules: {}}, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
    const sections = withEveningLists(railModel({desk: rail()}), {plan: PLAN, loop: {research_rules: {...LOOP.research_rules, fired: []}}});
    const noop = () => {};
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><LiveChartView d={d} view={view} sections={sections} selectedKey="tonight:INFY"
      range="1D" timeframe="5minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false}
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
      onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={Date.now()} staleSeconds={60} /></QueryClientProvider>);
    const order = [...html.matchAll(/<section[^>]*data-rail="([\w-]+)"/g)].map(m => m[1]);
    expect(order.indexOf(TONIGHT_ID)).toBe(order.indexOf('manual-watch') + 1);
    expect(order.indexOf(RESEARCH_FIRED_ID)).toBe(order.indexOf(TONIGHT_ID) + 1);
    const part = id => html.split(`data-rail="${id}"`)[1].split('</section>')[0];
    expect(part(TONIGHT_ID)).toContain('data-open="true"');
    expect(part(TONIGHT_ID)).toContain('INFY · PE');
    expect(part(TONIGHT_ID)).toContain('level 1,450.55 · against the market');
    expect(part(TONIGHT_ID)).toMatch(/data-rail-note="">RESEARCH · For Mon 9 Nov/);
    expect(part(RESEARCH_FIRED_ID)).toContain('No rule fired today');
    client.clear();
  });
});
