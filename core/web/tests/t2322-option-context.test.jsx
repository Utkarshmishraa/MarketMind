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
import {CONTEXT_NOTE, OI_LEARN, chainContext, wallPlacement} from '../lib/option-context.js';
import {OI_TOGGLES, oiOverlay} from '../components/chart/oi-levels.js';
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

describe('T-2322 the chart\'s option-chain switches', () => {
  it('carry the one module\'s teaching words', () => {
    for (const t of OI_TOGGLES) expect(t.learn).toBe(OI_LEARN[t.id]);
  });
  it('the Dashboard no longer reads an option chain', () => {
    for (const phase of ['preopen', 'session', 'closed']) expect(pageOrder('dashboard', phase)).not.toContain('oichain');
    expect(read('components/dashboard/Dashboard.jsx')).not.toMatch(/INSIGHT_QUERIES|option-context/);
  });
});
