// T-2322 (owner 29 Oct): option context on every page where it helps, from ONE shared module (lib/option-context.js).
// The chart's OI lines, the Desk's option-card line and the Dashboard's "Option chain · all indices" card all read it;
// each says "context, not a signal · not yet tested" (study T-2323) and carries the chart's Learn words. The chains below
// are SIMULATED /api/oi/analytics answers in market-data's shape (insight_data/domain/chain_view.oi_analytics_from_chain).
// Fails on the old code: there was no shared module (the derivation lived inside the chart's oi-levels.js), the Desk had
// no wall line and the Dashboard had no option-chain card.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {CHAIN_INDICES, CONTEXT_NOTE, NOT_TESTED, OI_LEARN, chainContext, indexChainSummary, optionCardLine, wallPlacement} from '../lib/option-context.js';
import {OI_TOGGLES, oiOverlay} from '../components/chart/oi-levels.js';
import OptionWallsLine, {optionSubjectOf} from '../components/desk/OptionWallsLine.jsx';
import {OptionChainBody, chainColumns} from '../components/dashboard/OptionChainCard.jsx';
import {buildView, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {INSIGHT_QUERIES} from '../hooks/useMarketInsight';
import {pageOrder} from '../lib/urgency.js';
import {configContext} from './support/config-context.js';

const web = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(web, rel), 'utf8');
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const at = (day, hm) => Date.parse(`${day}T${hm}:00+05:30`);
const NOW = at('2026-10-08', '11:41');
// SIMULATED: put OI largest at 25,000, call OI largest at 25,300 (WEAK), max pain 25,150, PCR 0.874
const CHAIN = {
  symbol: 'NIFTY', spot_price: 25142.5, atm_strike: 25150, pcr: 0.874, max_pain: 25150, expiry: '2026-10-13',
  source: 'KITE_LIVE', timestamp: '2026-10-08T11:40:00+05:30',
  walls: {support_strike: 25000, support_oi: 6123450, support_strength: 'CLEAR', resistance_strike: 25300, resistance_oi: 5899000, resistance_strength: 'WEAK'},
  strike_comparison: [
    {strike: 25000, ce_oi: 1200000, pe_oi: 6123450, ce_oi_chg: -15000, pe_oi_chg: 412300},
    {strike: 25300, ce_oi: 5899000, pe_oi: 900000, ce_oi_chg: -230500, pe_oi_chg: 10000},
  ],
};
const FALLBACK = {...CHAIN, source: 'KITE_LAST_SESSION', walls: {}, max_pain: null, pcr: null, strike_comparison: [], timestamp: '2026-10-07T15:29:00+05:30'};
const option = (strike, optionType = 'CE', stop = null, underlying = 'NIFTY') => ({underlying, strike, optionType, stop});

describe('T-2322 the shared option-context module', () => {
  it('derives the walls with today\'s change, max pain, PCR, expiry and the time from one chain answer', () => {
    const c = chainContext(CHAIN, {nowMs: NOW, staleAfterS: 120});
    expect(c).toMatchObject({stale: false, closed: false, asOf: Date.parse(CHAIN.timestamp), when: 'as of 11:40', label: 'from the option chain, as of 11:40'});
    expect(c.facts).toEqual({support: {strike: 25000, oi: 6123450, change: 412300, weak: false}, resist: {strike: 25300, oi: 5899000, change: -230500, weak: true},
      maxPain: 25150, pcr: 0.874, expiry: '2026-10-13'});
    expect(chainContext(null)).toBeNull();
    expect(chainContext({...CHAIN, source: 'KITE_STALE'}, {nowMs: at('2026-10-08', '11:44'), staleAfterS: 120}).when).toBe('as of 11:40, STALE 4 min');
    expect(chainContext(CHAIN, {nowMs: at('2026-10-08', '11:52'), staleAfterS: 120}).stale).toBe(true);
    expect(chainContext({...CHAIN, source: 'KITE_CLOSED', timestamp: '2026-10-07T15:30:00+05:30'}, {nowMs: at('2026-10-07', '22:00'), staleAfterS: 120}))
      .toMatchObject({closed: true, stale: false, when: 'last session, as of 15:30 on 7 Oct'});
  });

  it('the chart draws the module\'s figures and computes none of its own (one calculation)', () => {
    const on = {support: true, resist: true, maxPain: true, pcr: true};
    const o = oiOverlay(CHAIN, {on, symbol: 'NIFTY', nowMs: NOW, staleAfterS: 120});
    expect(o.facts).toEqual(chainContext(CHAIN, {nowMs: NOW, staleAfterS: 120}).facts);
    expect(o.note.endsWith(CONTEXT_NOTE)).toBe(true);
    const src = read('components/chart/oi-levels.js');
    expect(src).toMatch(/from '@\/lib\/option-context'/);
    expect(src).not.toMatch(/strike_comparison|Date\.parse|ageOf/);
  });

  it('places a level against the walls in words: above, under, at, between, one wall only', () => {
    const f = chainContext(CHAIN).facts;
    expect(wallPlacement(25400, f).text).toBe("above today's 25,300 call wall (most call OI)");
    expect(wallPlacement(24900, f).text).toBe("under today's 25,000 put wall (most put OI)");
    expect(wallPlacement(25300, f).text).toBe("at today's 25,300 call wall (most call OI)");
    expect(wallPlacement(25150, f).text).toBe("between today's 25,000 put wall (most put OI) and 25,300 call wall (most call OI)");
    expect(wallPlacement(25200, {resist: f.resist}).text).toBe("under today's 25,300 call wall (most call OI)");
    expect(wallPlacement(25200, {support: f.support}).text).toBe("above today's 25,000 put wall (most put OI)");
    expect(wallPlacement(null, f)).toBeNull();
    expect(wallPlacement(25200, {})).toBeNull();
  });
});

describe('T-2322 the Desk option-card line', () => {
  it('says where the strike and the underlying stop sit against today\'s walls, with the time and "not yet tested"', () => {
    expect(optionCardLine(option(25400, 'CE'), CHAIN, {nowMs: NOW, staleAfterS: 120})).toEqual({state: 'ready', asOf: Date.parse(CHAIN.timestamp),
      text: `NIFTY option chain: your 25,400 CE strike is above today's 25,300 call wall (most call OI) · as of 11:40 · context, not a signal · ${NOT_TESTED}`});
    const put = optionCardLine(option(24900, 'PE', 24950), CHAIN, {nowMs: NOW, staleAfterS: 120});
    expect(put.text).toBe("NIFTY option chain: your 24,900 PE strike is under today's 25,000 put wall (most put OI) · underlying stop NIFTY 24,950 sits "
      + `under today's 25,000 put wall (most put OI) · as of 11:40 · ${CONTEXT_NOTE}`);
    expect(optionCardLine(option(25200, 'CE', 25310), CHAIN, {nowMs: NOW}).text).toContain("strike is between today's 25,000 put wall (most put OI) and 25,300 call wall (most call OI) · underlying stop NIFTY 25,310 sits above today's 25,300 call wall");
  });

  it('labels a stale and a last-session chain, a failed read, a chain without walls, and a stock option (no chain)', () => {
    const stale = optionCardLine(option(25400), {...CHAIN, source: 'KITE_STALE'}, {nowMs: at('2026-10-08', '11:44'), staleAfterS: 120});
    expect(stale.state).toBe('stale');
    expect(stale.text).toContain('as of 11:40, STALE 4 min');
    const closed = optionCardLine(option(25400), {...CHAIN, source: 'KITE_CLOSED', timestamp: '2026-10-07T15:30:00+05:30'}, {nowMs: at('2026-10-07', '22:00')});
    expect(closed).toMatchObject({state: 'closed'});
    expect(closed.text).toContain('last session, as of 15:30 on 7 Oct');
    expect(optionCardLine(option(25400), FALLBACK, {nowMs: at('2026-10-07', '22:00')}).text)
      .toBe(`NIFTY option chain: no put or call wall in this answer · last session, as of 15:29 on 7 Oct · ${CONTEXT_NOTE}`);
    expect(optionCardLine(option(25400), null, {error: 'HTTP 503'})).toMatchObject({state: 'error', text: 'Option chain of NIFTY unavailable (HTTP 503); no wall placement.'});
    expect(optionCardLine(option(25400), null, {loading: true})).toMatchObject({state: 'loading'});
    expect(optionCardLine(option(1500, 'CE', null, 'RELIANCE'), null)).toMatchObject({state: 'unavailable', text: 'Option-chain walls: option chain built for indices only.'});
    expect(optionCardLine({underlying: 'NIFTY', strike: null, optionType: 'CE'}, CHAIN)).toBeNull();   // not an option: no line
    expect(optionCardLine({underlying: 'NIFTY', strike: 25000, optionType: 'FUT'}, CHAIN)).toBeNull();
  });

  it('reads the option of an idea row and of a waiting row; a TEST row or a kind without a contract has none', () => {
    const contract = {tradingsymbol: 'NIFTY26O1325400CE', underlying: 'NIFTY', strike: 25400, option_type: 'CE', expiry: '2026-10-13'};
    const idea = {idea_id: 'I1', symbol: 'NIFTY', underlying_invalidation: 25050, contract};
    expect(optionSubjectOf({kind: 'idea', src: {payload: {contract}}, idea})).toEqual({underlying: 'NIFTY', strike: 25400, optionType: 'CE', stop: 25050});
    expect(optionSubjectOf({kind: 'waiting', src: {idea}})).toEqual({underlying: 'NIFTY', strike: 25400, optionType: 'CE', stop: 25050});
    expect(optionSubjectOf({kind: 'idea', test: true, src: {payload: {contract}}, idea})).toBeNull();
    expect(optionSubjectOf({kind: 'plan', src: {contract}})).toBeNull();
    expect(optionSubjectOf({kind: 'idea', src: {payload: {contract: {...contract, option_type: null}}}, idea: null})).toBeNull();
  });

  it('live 30 Oct: your open index option and a contract waiting for its trigger get the line too', () => {
    // the Tracker's /monitor active row (NIFTY NOV 22850 CE, your own trade: no idea linked) names underlying, strike and type
    const position = {kind: 'position', src: {tradingsymbol: 'NIFTY26NOV22850CE', kind: 'OPTION', underlying: 'NIFTY', strike: 22850, option_type: 'CE', idea: null}};
    expect(optionSubjectOf(position)).toEqual({underlying: 'NIFTY', strike: 22850, optionType: 'CE', stop: null});
    const linked = {...position, src: {...position.src, idea: {idea_id: 'I2', underlying_invalidation: 22800}}};
    expect(optionSubjectOf(linked).stop).toBe(22800);
    expect(optionSubjectOf({kind: 'position', src: {tradingsymbol: 'NIFTY26NOVFUT', kind: 'FUTURE', underlying: 'NIFTY'}})).toBeNull();
    const watch = {kind: 'watch', src: {payload: {contract: {underlying: 'NIFTY', strike: 22900, option_type: 'CE'}}}, waitFacts: {voidAt: 22880}};
    expect(optionSubjectOf(watch)).toEqual({underlying: 'NIFTY', strike: 22900, optionType: 'CE', stop: 22880});
    expect(optionSubjectOf({kind: 'watch', src: {payload: {symbol: 'NIFTY', bullish_above: 22961.95}}})).toBeNull();   // index levels: no contract
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity}}});
    const chain = {...CHAIN, walls: {...CHAIN.walls, support_strike: 22800, resistance_strike: 23000}, strike_comparison: []};
    client.setQueryData(INSIGHT_QUERIES.oi('NIFTY').queryKey, chain);
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={position} now={NOW} staleAfterS={120} /></QueryClientProvider>);
    expect(html).toMatch(/data-testid="option-walls-line"[^>]*data-state="ready"/);
    expect(text(html)).toContain('NIFTY option chain: your 22,850 CE strike is between today');
    expect(text(html)).toMatch(/22,800 put wall[\s\S]*23,000 call wall/);
    client.clear();
  });

  it('renders the line from the chart\'s chain read (same query key) and adds the chart\'s Learn words in Learn mode', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity}}});
    client.setQueryData(INSIGHT_QUERIES.oi('NIFTY').queryKey, CHAIN);
    const contract = {underlying: 'NIFTY', strike: 25400, option_type: 'CE'};
    const row = {kind: 'waiting', src: {idea: {contract}}};
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={row} now={NOW} staleAfterS={120} learn /></QueryClientProvider>);
    expect(html).toMatch(/data-testid="option-walls-line"[^>]*data-state="ready"/);
    expect(text(html)).toContain("your 25,400 CE strike is above today's 25,300 call wall (most call OI) · as of 11:40");
    expect(text(html)).toContain(text(OI_LEARN.support));
    expect(text(html)).toContain(text(OI_LEARN.resist));
    const plain = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={row} now={NOW} /></QueryClientProvider>);
    expect(plain).not.toMatch(/data-learn/);
    client.clear();
    // context only: the Desk's lanes, steps and approvals never read it
    for (const f of ['lib/desk-logic/desk-model.js', 'lib/desk-logic/desk-rows.js', 'lib/desk-logic/desk-view.js']) expect(read(f)).not.toMatch(/option-context|optionCardLine/);
  });
});

describe('T-2322 the Dashboard "Option chain · all indices" card', () => {
  const reads = [{data: CHAIN}, {data: {...CHAIN, symbol: 'BANKNIFTY', pcr: 1.12}}, {error: 'HTTP 503'}, {data: FALLBACK}];

  it('shows the four indices side by side with PCR, put wall, call wall, max pain and the time; an unavailable index says why', () => {
    const cols = chainColumns(reads, {nowMs: NOW, staleAfterS: 120});
    expect(cols.map(c => [c.symbol, c.state])).toEqual([['NIFTY', 'ready'], ['BANKNIFTY', 'ready'], ['FINNIFTY', 'unavailable'], ['MIDCPNIFTY', 'unavailable']]);
    expect(CHAIN_INDICES).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']);
    expect(cols[0].rows.map(r => [r.label, r.value])).toEqual([['PCR', '0.87'], ['Put wall (most put OI)', '25,000 (+4,12,300 today)'],
      ['Call wall (most call OI)', '25,300 (−2,30,500 today) · weak'], ['Max pain', '25,150']]);
    expect(cols[0].when).toBe('as of 11:40');
    expect(cols[2].reason).toBe('chain read failed (HTTP 503)');
    expect(cols[3].reason).toMatch(/last session's chain carries no walls, PCR or max pain/);
    expect(indexChainSummary('NIFTY', null, {loading: true})).toMatchObject({state: 'loading'});
    const html = renderToStaticMarkup(<OptionChainBody columns={cols} />);
    expect(html.match(/data-testid="oi-chain"/g)).toHaveLength(4);
    expect(text(html)).toMatch(/NIFTY PCR 0\.87 Put wall \(most put OI\) 25,000.*Max pain 25,150 as of 11:40 · expiry 2026-10-13/);
    expect(text(html)).toContain('FINNIFTY Unavailable: chain read failed (HTTP 503)');
    expect(text(html)).toContain(`From the option chain · ${CONTEXT_NOTE}`);
    expect(html).not.toMatch(/data-learn/);
  });

  it('a stale chain is labelled in its column', () => {
    const [nifty] = chainColumns([{data: {...CHAIN, source: 'KITE_STALE'}}], {nowMs: at('2026-10-08', '11:44'), staleAfterS: 120});
    expect(nifty).toMatchObject({state: 'stale', when: 'as of 11:40, STALE 4 min'});
  });

  it('Learn mode adds the chart\'s own teaching words for PCR, the walls and max pain (one source)', () => {
    const html = renderToStaticMarkup(<OptionChainBody columns={chainColumns(reads, {nowMs: NOW})} learn />);
    for (const k of ['pcr', 'support', 'resist', 'maxPain']) {
      expect(html).toMatch(new RegExp(`data-learn="oi:${k}"`));
      expect(text(html)).toContain(text(OI_LEARN[k]));
    }
    for (const t of OI_TOGGLES) expect(t.learn).toBe(OI_LEARN[t.id]);   // the chart's switches carry the same words
  });

  it('is a Dashboard card (info, in the page order) built from the page\'s chain reads', () => {
    const {schedule, calendar, staleSeconds, rules} = configContext();
    const now = at('2026-10-08', '11:41');
    const ui = {selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
    const universe = {name: 'NIFTY 50', status: 'READY', items: []};
    const view = buildView({config: {schedule, calendar, staleSeconds, rules}, now, insight: {data: null, error: ''}, universe, catalogue: {rows: []},
      monitor: {data: null, error: ''}, plan: {data: null, error: 'x'}, news: {data: null, error: ''}, ui, chains: reads, learn: true});
    expect(view.chains.map(c => c.symbol)).toEqual(CHAIN_INDICES);
    const card = dashboardCards({view, ui, set: {}, universe, cols: null, now}).find(c => c.id === 'oichain');
    expect(card).toMatchObject({title: 'Option chain · all indices', urgency: 'info'});
    for (const phase of ['preopen', 'session', 'closed']) expect(pageOrder('dashboard', phase)).toContain('oichain');
    const page = read('components/dashboard/Dashboard.jsx');
    expect(page).toMatch(/INSIGHT_QUERIES\.oi\(s, \{intervalMs: CHAIN_POLL_MS\}\)/);
  });
});
