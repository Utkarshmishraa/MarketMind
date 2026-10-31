// T-2322 (owner 29 Oct): option context on every page where it helps, from ONE shared module (lib/option-context.js).
// The chart's OI lines and the Desk's option-card line read it (T-2507: the Dashboard's "Option chain · all indices" card
// left; option positions are the Options page's);
// each says "context, not a signal · not yet tested" (study T-2323) and carries the chart's Learn words. The chains below
// are SIMULATED /api/oi/analytics answers in market-data's shape (insight_data/domain/chain_view.oi_analytics_from_chain).
// Fails on the old code: there was no shared module (the derivation lived inside the chart's oi-levels.js), the Desk had
// no wall line and the Dashboard had no option-chain card.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {CONTEXT_NOTE, NOT_TESTED, OI_LEARN, chainContext, optionCardLine, wallPlacement} from '../lib/option-context.js';
import {OI_TOGGLES, oiOverlay} from '../components/chart/oi-levels.js';
import OptionWallsLine, {optionSubjectOf, strikeContextLine} from '../components/desk/OptionWallsLine.jsx';
import {INSIGHT_QUERIES} from '../hooks/useMarketInsight';
import {pageOrder} from '../lib/urgency.js';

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

  it('live 30 Oct: a contract waiting for its trigger gets the line too; an open trade has none on the Desk (T-2507 B2: Trades)', () => {
    expect(optionSubjectOf({kind: 'position', src: {tradingsymbol: 'NIFTY26NOV22850CE', kind: 'OPTION', underlying: 'NIFTY', strike: 22850, option_type: 'CE', idea: null}})).toBeNull();
    const watch = {kind: 'watch', src: {payload: {contract: {underlying: 'NIFTY', strike: 22900, option_type: 'CE'}}}, waitFacts: {voidAt: 22880}};
    expect(optionSubjectOf(watch)).toEqual({underlying: 'NIFTY', strike: 22900, optionType: 'CE', stop: 22880});
    expect(optionSubjectOf({kind: 'watch', src: {payload: {symbol: 'NIFTY', bullish_above: 22961.95}}})).toBeNull();   // index levels: no contract
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity}}});
    const chain = {...CHAIN, walls: {...CHAIN.walls, support_strike: 22800, resistance_strike: 23000}, strike_comparison: []};
    client.setQueryData(INSIGHT_QUERIES.oi('NIFTY').queryKey, chain);
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={watch} now={NOW} staleAfterS={120} /></QueryClientProvider>);
    expect(html).toMatch(/data-testid="option-walls-line"[^>]*data-state="ready"/);
    expect(text(html)).toContain('NIFTY: your 22,900 CE strike is between the most put positions (22,800) and the most call positions (23,000)');
    client.clear();
  });

  // T-2507 B2 (design 8.2 / 8.3): the line says what the positions at the strike are doing in option-context.js words
  // ("Calls being written at 25,400"), never OI, wall, writer or buyer on the face; the untested note is the tooltip.
  // Fails on the old code: the line was optionCardLine's "today's 25,300 call wall (most call OI)" with no build-up words.
  it('says where the strike sits and what positions there are doing, in plain words', () => {
    const atm = {data: [{symbol: 'NIFTY', strikes_matrix: [{strike: 25400, call: {buildup: 'SHORT_BUILDUP'}, put: {buildup: 'LONG_BUILDUP'}}]}]};
    const line = strikeContextLine(option(25400, 'CE', 25050), CHAIN, atm, {nowMs: NOW, staleAfterS: 120});
    expect(line).toMatchObject({state: 'ready', asOf: Date.parse(CHAIN.timestamp), title: CONTEXT_NOTE});
    expect(line.text).toBe('NIFTY: your 25,400 CE strike is above the most call positions (25,300) · Calls being written at 25,400 · '
      + 'underlying stop 25,050 is between the most put positions (25,000) and the most call positions (25,300) · as of 11:40 · context, not a signal');
    expect(strikeContextLine(option(24900, 'PE'), CHAIN, atm, {nowMs: NOW}).text).toMatch(/^NIFTY: your 24,900 PE strike is below the most put positions \(25,000\) · as of/);
    expect(strikeContextLine(option(25300, 'PE'), CHAIN, null, {nowMs: NOW}).text).toMatch(/strike is at the most call positions · as of/);
    for (const l of [line, strikeContextLine(option(25000, 'PE'), CHAIN, atm, {nowMs: NOW})]) expect(l.text).not.toMatch(/\bOI\b|wall|writer|buyer|build-?up/i);
    expect(strikeContextLine(option(1500, 'CE', null, 'RELIANCE'), null, null).text).toBe('Option strike context: option chain built for indices only.');
    expect(strikeContextLine(option(25400), null, null, {error: 'HTTP 503'}).text).toBe('Option chain of NIFTY unavailable (HTTP 503).');
    expect(strikeContextLine({underlying: 'NIFTY', strike: 25000, optionType: 'FUT'}, CHAIN, atm)).toBeNull();
  });

  it('renders the line from the chart\'s chain read (same query keys) and adds the chart\'s Learn words in Learn mode', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity}}});
    client.setQueryData(INSIGHT_QUERIES.oi('NIFTY').queryKey, CHAIN);
    client.setQueryData(INSIGHT_QUERIES.atm().queryKey, {data: [{symbol: 'NIFTY', strikes_matrix: [{strike: 25400, call: {buildup: 'LONG_BUILDUP'}}]}]});
    const contract = {underlying: 'NIFTY', strike: 25400, option_type: 'CE'};
    const row = {kind: 'waiting', src: {idea: {contract}}};
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={row} now={NOW} staleAfterS={120} learn /></QueryClientProvider>);
    expect(html).toMatch(/data-testid="option-walls-line"[^>]*data-state="ready"/);
    expect(text(html)).toContain('your 25,400 CE strike is above the most call positions (25,300) · Calls being bought at 25,400 · as of 11:40');
    expect(text(html)).toContain(text(OI_LEARN.support));
    expect(text(html)).toContain(text(OI_LEARN.resist));
    const plain = renderToStaticMarkup(<QueryClientProvider client={client}><OptionWallsLine row={row} now={NOW} /></QueryClientProvider>);
    expect(plain).not.toMatch(/data-learn/);
    client.clear();
    // context only: the Desk's lanes, steps and approvals never read it
    for (const f of ['lib/desk-logic/desk-model.js', 'lib/desk-logic/desk-rows.js', 'lib/desk-logic/desk-view.js']) expect(read(f)).not.toMatch(/option-context|optionCardLine/);
  });
});

// T-2507: the Dashboard card left (Options is the one home of option positions); the chart's switches keep the words
describe('T-2322 the chart\'s option-chain switches', () => {
  it('carry the one module\'s teaching words', () => {
    for (const t of OI_TOGGLES) expect(t.learn).toBe(OI_LEARN[t.id]);
  });
  it('the Dashboard no longer reads an option chain', () => {
    for (const phase of ['preopen', 'session', 'closed']) expect(pageOrder('dashboard', phase)).not.toContain('oichain');
    expect(read('components/dashboard/Dashboard.jsx')).not.toMatch(/INSIGHT_QUERIES|option-context/);
  });
});
