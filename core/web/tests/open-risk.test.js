// T-2507 C: lib/open-risk.ts is the one reader of the money at risk at the stops: the header total (openRiskTotal) and
// each open trade's "₹x to stop" (tradeRisk), segment-generic (option buy and sell, futures, stocks).
import {describe, expect, it} from 'vitest';
import {OPEN_RISK_HREF, byRiskAtStop, openRiskTotal, tradeRisk} from '../lib/open-risk';

const riskDay = {open_risk: 16394, realised_net: -42264, legs: [{name: 'A', current_stop: 1}, {name: 'B', current_stop: 2}, {name: 'C', current_stop: 3}], unavailable: {}};

describe('openRiskTotal (header: "3 open · ₹x at stops")', () => {
  it('says the count and the server total, linking Trades sorted by risk, never a P&L figure', () => {
    const v = openRiskTotal(riskDay);
    expect(v).toMatchObject({text: '3 open · ₹16,394 at stops', open: 3, risk: 16394, state: 'ok', tone: 'crit', href: '/trades?sort=risk'});
    expect(JSON.stringify(v)).not.toMatch(/42,264|realised/);
    expect(OPEN_RISK_HREF).toBe('/trades?sort=risk');
  });
  it('is not known when a leg has no stop or the server could not sum, and says why', () => {
    expect(openRiskTotal({...riskDay, legs: [{name: 'NIFTY 24500 CE', current_stop: null}]})).toMatchObject({text: '1 open · risk not known', state: 'unavailable', tone: 'act'});
    expect(openRiskTotal({open_risk: null, legs: [{}], unavailable: {used: 'charges unknown on X'}})).toMatchObject({text: '1 open · risk not known', title: 'charges unknown on X'});
  });
  it('is never blank: at least the measured legs, the unmeasured one named (committee review 13 Nov)', () => {
    const v = openRiskTotal({open_risk: null, open_risk_at_least: 34280, open_risk_unknown: ['SENSEX 82600 CE'],
      legs: [{name: 'SENSEX 82600 CE', current_stop: null}, {name: 'NIFTY JAN FUT', current_stop: 24800}], unavailable: {open_risk: 'no stop set on SENSEX 82600 CE'}});
    expect(v).toMatchObject({text: '2 open · at least ₹34,280 at stops', state: 'partial', risk: 34280});
    expect(v.title).toMatch(/not counted SENSEX 82600 CE/);
  });
  it('names the account the total covers when the server says whose it is (committee review 13 Nov, action 6)', () => {
    const scope = {id: 'second', letter: 'b', label: 'Account B (main)', role: 'book'};
    expect(openRiskTotal({...riskDay, scope}).text).toBe('Account B (main): 3 open · ₹16,394 at stops');
    expect(openRiskTotal({open_risk: 0, legs: [], scope}).text).toBe('Account B (main): no open trades');
    // T-4317: the title says whose legs the total counts
    expect(openRiskTotal({...riskDay, scope}).title).toContain("Counts Account B (main) only; the other account's open legs are not in this total.");
    expect(openRiskTotal(riskDay).title).not.toContain('Counts ');
    expect(openRiskTotal(riskDay).text).toBe('3 open · ₹16,394 at stops');            // one account: no name needed
  });
  it('separates no trades, loading, unreadable and private', () => {
    expect(openRiskTotal({open_risk: 0, legs: []})).toMatchObject({text: 'No open trades', state: 'none', open: 0});
    expect(openRiskTotal(null, {loading: true}).text).toBe('Open risk …');
    expect(openRiskTotal(null)).toMatchObject({text: 'Open risk not known', state: 'unavailable'});
    expect(openRiskTotal(null, {error: new Error('Trades are private to the account owner')})).toMatchObject({text: 'Trades private', state: 'private'});
  });
});

describe('tradeRisk (Trades open row: "₹x to stop")', () => {
  const buy = {side: 'BUY', quantity: 75, ltp: 120, risk_now: {stop: 100, stop_source: 'USER_PLAN', risk_at_stop: 1612.4, entry_charges: 20, exit_charges: 21, exit_slippage: 40}};
  it('reads the Tracker risk at the stop in force (an option buy)', () => {
    expect(tradeRisk(buy)).toMatchObject({state: 'ok', value: 1612.4, text: '₹1,612 to stop', stop: 100, source: 'USER_PLAN', passed: false});
  });
  it('works for an option sell or a short future: the stop is above, a price above it has passed it', () => {
    const sell = {side: 'SELL', quantity: -50, ltp: 210, risk_now: {stop: 200, risk_at_stop: 900}};
    expect(tradeRisk(sell)).toMatchObject({state: 'ok', text: '₹900 to stop', passed: true});
    expect(tradeRisk({...sell, ltp: 180}).passed).toBe(false);
  });
  it('a stop past the entry keeps a gain (a stock with a trailed stop), never "₹0 to stop"', () => {
    expect(tradeRisk({side: 'BUY', ltp: 1500, risk_now: {stop: 1450, risk_at_stop: -2300}})).toMatchObject({state: 'locked', text: 'Stop keeps ₹2,300'});
  });
  it('no stop and an unknown figure are said in words, never ₹0', () => {
    expect(tradeRisk({risk_now: {stop: null}})).toMatchObject({state: 'nostop', value: null, text: 'No stop'});
    expect(tradeRisk({})).toMatchObject({state: 'nostop'});
    expect(tradeRisk({risk_now: {stop: 50, risk_at_stop: null, gross_at_stop: -800, reason: 'charges unknown'}})).toMatchObject({state: 'unknown', value: null, gross: -800, reason: 'charges unknown'});
  });
  it('byRiskAtStop: no stop first, then not known, then the most money at risk', () => {
    const a = {id: 'a', risk_now: {stop: 1, risk_at_stop: 500}}, b = {id: 'b', risk_now: {stop: 1, risk_at_stop: 4200}};
    const c = {id: 'c', risk_now: {}}, d = {id: 'd', risk_now: {stop: 1, risk_at_stop: null}}, e = {id: 'e', risk_now: {stop: 1, risk_at_stop: -10}};
    expect(byRiskAtStop([a, e, b, d, c]).map(x => x.id)).toEqual(['c', 'd', 'b', 'a', 'e']);
    expect(byRiskAtStop([{p: a}, {p: b}], r => r.p).map(r => r.p.id)).toEqual(['b', 'a']);
  });
});
