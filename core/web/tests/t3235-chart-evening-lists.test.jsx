// T-3235 (owner 8 Nov 2026: "do we have the watchlist that we get from backtest available on the charts page for quick
// review like other cards? no extra information which is already available on the dashboard"): the Charts rail lists
// "Tonight's list" (the premarket plan's tomorrow watchlist) and "Research rules fired today" (the research-loop read's
// `research_rules` block) right after Manual watch; each row is the name, its side, its level and one mark, and a click
// opens that name's chart. Fails on the old code: the rail had no such sections (components/chart/evening-lists.js did not
// exist) and a list row had no way to open its chart. Every payload is SIMULATED; no clock is read.
// Owner 12 Nov 2026: the provisional (15:10) and the evening list are their own sections, each row with the Dashboard's
// pick fields (sector, level, price, change, distance), and a row opens the chart with its trigger levels as lines.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {ChartsView} from '../components/chart/ChartsView.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {resolveView} from '../components/chart/model.js';
import {railSelection} from '../components/chart/rail-model.js';
import {PROVISIONAL_ID, RESEARCH_FIRED_ID, SHORTLIST_ID, TONIGHT_ID, listLevelLines, listSection, nextUpSection, researchFiredSection, withEveningLists} from '../components/chart/evening-lists.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
const FIXED_NOW = Date.parse('2026-11-16T19:00:00+05:30');   // a fixed clock, never the wall clock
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
const rail = () => [{id: 'my-trades', title: 'My trades', open: true, empty: 'No trade today', items: []}, WATCH,
  {id: 'desk-decide', lane: 'decide', title: 'Ready to take', open: true, empty: 'Nothing ready.', items: []}];

const SECTORS = new Map([['M&M', 'Automobile and Auto Components'], ['INFY', 'Information Technology']]);
const sectorOf = sym => SECTORS.get(sym) || '';

describe('T-3235 Charts rail: the next session\'s lists and the research rules fired today', () => {
  it('the provisional list, the evening list and the fired rules follow Manual watch, in that order', () => {
    const all = withEveningLists(rail(), {plan: PLAN, loop: LOOP, sectorOf});
    expect(all.map(s => s.id)).toEqual(['my-trades', 'manual-watch', PROVISIONAL_ID, TONIGHT_ID, SHORTLIST_ID, RESEARCH_FIRED_ID, 'desk-decide']);
    const [provisional, tonight, , fired] = all.slice(2, 6);
    expect(provisional).toMatchObject({title: 'Early list (15:10)', items: [], empty: 'Fills at about 15:10 on a trading day, for the next session'});
    expect(tonight.title).toBe('Evening list');
    expect(tonight.items.map(r => r.label)).toEqual(['M&M · CE', 'INFY · PE', 'NIFTY 50 · both ways']);
    expect(tonight.items[1].sub).toBe('Information Technology · level 1,450.55 · against the market');
    expect(tonight.items[2].sub).toBe('Sector not known · levels 25,480.00 / 25,210.40');
    // no reasons, backtest / paper text or stretch line on the rail (they stay on Home)
    expect(JSON.stringify(tonight)).not.toMatch(/previous day|Backtest|average/);
    expect(tonight.note).toBe('For Mon 9 Nov, from Fri 6 Nov\'s close: 3 picks · research, not alerts');
    expect(fired.title).toBe('Research signals');
    expect(fired.items.map(r => [r.label, r.sub])).toEqual([
      ['TCS · long', 'level 4,120.50 · 1 signal · Small edge on past data'],
      ['NIFTY 50 · short', 'level 24,310.50 · 1 signal · No edge on past data'],
    ]);
    expect(fired.note).toBe('Last session\'s research signals (Fri 6 Nov) · research only, not alerts');
    expect(JSON.stringify(fired)).not.toMatch(/a trade after costs|paragraph/);
  });

  it('a list row has the Dashboard\'s fields: sector, CE / PE and the level, price and time, change, distance', () => {
    const pick = {symbol: 'INFY', close: 1460, previous_close: 1480, plain: {direction: 'PE, bearish'},
      live: {state: 'WAITING', at: 'Fri 6 Nov close', triggers: [{level: 1450.55, side: 'PE', state: 'not reached yet'}]}};
    const plan = {tomorrow_watchlist: {...PLAN.tomorrow_watchlist, provisional: true, picks: [pick]}};
    const [row] = listSection(plan, {provisional: true, sectorOf}).items;
    expect(row.sub).toBe('Information Technology · PE below 1,450.55 · ₹1,460.00 Fri 6 Nov close · −₹20.00 (−1.35 %) · ₹9.45 (0.6 %) to the PE level');
    expect(listSection(plan, {sectorOf}).items).toEqual([]);   // the evening list is not built yet
  });

  it('a row click asks for that name\'s chart with its trigger levels drawn as lines', () => {
    const [tonight, , fired] = withEveningLists(rail(), {plan: PLAN, loop: LOOP}).slice(3, 6);
    const pick = railSelection(tonight.items[0]);
    expect(pick).toEqual({kind: 'stock', symbol: 'M&M', label: 'M&M', key: 'tonight:M&M', levels: [{level: 3287.2, side: 'CE'}]});
    expect(listLevelLines(pick)).toMatchObject([{price: 3287.2, title: 'Up level 3,287.20', group: 'idea', lineStyle: 2}]);
    expect(railSelection(tonight.items[2])).toMatchObject({kind: 'index', symbol: 'NIFTY', levels: [{level: 25480}, {level: 25210.4}]});
    expect(railSelection(fired.items[0])).toMatchObject({kind: 'stock', symbol: 'TCS'});
    expect(railSelection(fired.items[1])).toMatchObject({kind: 'index', symbol: 'NIFTY'});
    expect(listLevelLines({kind: 'stock', symbol: 'TCS'})).toEqual([]);
  });

  it('Next up: the scanner\'s shortlist with the same fields, its level a line; off-market it says when it scans', () => {
    const read = {state: 'READY', label: 'RESEARCH', at: '2026-11-12T10:15:00+05:30', scanned: 212, shortlist: [
      {symbol: 'INFY', side: 'CE', level: 1530, level_kind: 'list', distance_pct: 1.32, close: 1510, close_at: '2026-11-12T10:15:00+05:30',
        previous_close: 1500, change_pct: 0.67, sector: 'Information Technology'},
      {symbol: 'XYZ', side: 'PE', level: 95, level_kind: 'previous day', distance_pct: 0, close: 94.5, previous_close: 100, sector: 'Metals & Mining'}]};
    const sec = nextUpSection(read);
    expect(sec).toMatchObject({id: SHORTLIST_ID, title: 'Next up (in session)', note: 'at the 10:15 close · 212 names scanned · research, not alerts'});
    expect(sec.items.map(r => [r.label, r.sub])).toEqual([
      ['INFY · CE', 'Information Technology · CE above 1,530.00 · ₹1,510.00 10:15 close · +₹10.00 (+0.67 %) · ₹20.00 (1.3 %) to the CE level'],
      ['XYZ · PE', 'Metals & Mining · PE below 95.00 · ₹94.50 · −₹5.50 (−5.50 %) · PE level passed'],
    ]);
    expect(listLevelLines(railSelection(sec.items[0]))).toMatchObject([{price: 1530, title: 'Up level 1,530.00'}]);
    expect(nextUpSection({state: 'NONE', shortlist: [], note: 'Scans the 5-minute closes of a trading session'}))
      .toMatchObject({items: [], empty: 'Fills in session: names near their level at each 5-minute close'});
    expect(nextUpSection(undefined, {error: true}).empty).toBe('Next up could not be read');
  });

  it('empty and not-built states say so in plain words', () => {
    expect(listSection(undefined).empty).toBe('Reading the list…');
    expect(listSection(undefined, {error: true}).empty).toBe('The list could not be read');
    expect(listSection({tomorrow_watchlist: {state: 'NONE', picks: [], target_session: null}})).toMatchObject({items: [], empty: 'Fills after the close, for the next session'});
    expect(researchFiredSection({research_rules: {state: 'UNAVAILABLE', reason: 'not run'}})).toMatchObject({items: [], empty: 'Built each night after the close'});
    expect(researchFiredSection({status: 'OK'})).toMatchObject({items: [], empty: 'Built each night after the close'});
    expect(researchFiredSection(undefined, {error: true}).empty).toBe('Research signals could not be read');
    const none = researchFiredSection({research_rules: {...LOOP.research_rules, fired: []}});
    expect(none).toMatchObject({items: [], empty: 'No research rule fired that session', note: 'Last session\'s research signals (Fri 6 Nov) · research only, not alerts'});
  });

  it('a list past its session is shown labelled with that session', () => {
    const past = listSection({tomorrow_watchlist: {...PLAN.tomorrow_watchlist, state: 'PAST', title: 'Last watchlist',
      heading: 'For Fri 6 Nov, from Thu 5 Nov\'s close: 3 picks'}});
    expect(past.note).toBe('Last watchlist · For Fri 6 Nov, from Thu 5 Nov\'s close: 3 picks · research, not alerts');
    expect(past.items).toHaveLength(3);
  });

  it('the rail draws both sections after Manual watch with their rows, note and empty line', () => {
    const {schedule, calendar, staleSeconds} = configContext();
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const d = deriveChart({payload: {symbol: 'NIFTY', candles: [], source: 'kite', levels: {}, is_index: true}, timeframe: '5minute',
      nowSec: Math.floor(Date.parse('2026-11-08T05:00:00+05:30') / 1000), config: {schedule, calendar, staleSeconds, rules: {}}, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
    const sections = withEveningLists(rail(), {plan: PLAN, loop: {research_rules: {...LOOP.research_rules, fired: []}}});
    const noop = () => {};
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={sections} selectedKey="tonight:INFY"
      range="1D" timeframe="5minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false}
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
      onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={FIXED_NOW} staleSeconds={60} /></QueryClientProvider>);
    const order = [...html.matchAll(/<section[^>]*data-rail="([\w-]+)"/g)].map(m => m[1]);
    expect(order.indexOf(PROVISIONAL_ID)).toBe(order.indexOf('manual-watch') + 1);
    expect(order.indexOf(TONIGHT_ID)).toBe(order.indexOf(PROVISIONAL_ID) + 1);
    expect(order.indexOf(SHORTLIST_ID)).toBe(order.indexOf(TONIGHT_ID) + 1);
    expect(order.indexOf(RESEARCH_FIRED_ID)).toBe(order.indexOf(SHORTLIST_ID) + 1);
    const part = id => html.split(`data-rail="${id}"`)[1].split('</section>')[0];
    expect(part(TONIGHT_ID)).toContain('data-open="true"');
    // UI WP-2 (spec CH5): a list row is the name and one side chip; its facts are the row's tooltip
    expect(part(TONIGHT_ID)).toMatch(/INFY <span class="ui-chip" data-testid="rail-chip">Down<\/span>/);
    expect(part(TONIGHT_ID)).toContain('Sector not known · level 1,450.55 · against the market');
    expect(part(TONIGHT_ID)).toMatch(/data-rail-note="">For Mon 9 Nov/);
    expect(part(RESEARCH_FIRED_ID)).toContain('No research rule fired that session');
    client.clear();
  });
});
