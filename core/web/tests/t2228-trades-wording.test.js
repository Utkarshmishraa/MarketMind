// T-2228 (live 29 Oct, RELIANCE NOV 1200 CE): Trades said "If the price falls to MIA rule stop ₹38.15" while the price
// ₹27.70 was already below it, and a leg carried from 28 Oct said "opened 09:27 ... (all of today's buys)". The stop line
// is directional (below the stop for a buy, above it for a short = already passed) and a carried leg names its carry.
// Fails on the old code (the "If the price falls" sentence, "opened 09:27", "all of today's buys"). SIMULATED shapes,
// fixed clock.
import {describe, expect, it} from 'vitest';
import {riskSentence} from '../components/personal/plain.js';
import {kitePositionLine, kiteReconcile, openedWords} from '../components/personal/model.js';

const NOW = Date.parse('2026-10-29T05:00:00Z');                 // 10:30 IST, 29 Oct
const LEG = {status: 'OPEN', side: 'BUY', quantity: 500, avg_price: 32.15, ltp: 27.7, lot_size: 500, kind: 'OPTION',
  tradingsymbol: 'SIMSTK26NOV1200CE', risk_now: {stop: 38.15, stop_source: 'MIA_RULE', risk_at_stop: null, gross_at_stop: 3000}};

describe('T-2228 a stop the price is already past', () => {
  it('a buy below its stop: the stop has been passed, never "if the price falls"', () => {
    const s = riskSentence(LEG);
    expect(s.text).toBe('The price ₹27.70 is already below the rule stop ₹38.15: the stop has been passed.');
    expect(s.text).not.toMatch(/If the price falls/);
  });
  it('a short above its stop says above; a price on the right side keeps the "if" sentence', () => {
    const short = {...LEG, side: 'SELL', ltp: 41, risk_now: {stop: 40, stop_source: 'MIA_RULE', risk_at_stop: 300}};
    expect(riskSentence(short).text).toBe('The price ₹41.00 is already above the rule stop ₹40.00: the stop has been passed.');
    expect(riskSentence({...short, ltp: 39}).text).toMatch(/^If the price rises to the rule stop ₹40\.00, you lose about/);
    expect(riskSentence({...LEG, ltp: 40}).text).toMatch(/^If the price falls to the rule stop ₹38\.15, you keep about/);
  });
});

describe('T-2228 a leg carried from an earlier session', () => {
  const carried = {...LEG, opened_at: '2026-10-28T03:57:00Z', carried: true};   // 09:27 IST on 28 Oct
  it('names the carry and its day, not "opened 09:27" as if today', () => {
    const w = openedWords(carried, NOW);
    expect(w).toMatch(/^carried from .*28.* \(opened 09:27 that day\)$/);
    expect(openedWords({...carried, carried: undefined}, NOW)).toBe(w);              // the day alone says it too
    expect(openedWords({...LEG, opened_at: '2026-10-29T03:57:00Z'}, NOW)).toBe('opened 09:27');
    expect(openedWords({...LEG, carried: true}, NOW)).toBe('carried from an earlier session');
  });
  it("Kite's average counts the carried lots, never only today's buys", () => {
    const kite = kiteReconcile({net: [{tradingsymbol: LEG.tradingsymbol, average_price: 30.1, quantity: 500, overnight_quantity: 500,
      buy_quantity: 0, sell_quantity: 0, pnl: -1200}]}, {items: [carried]});
    const line = kitePositionLine(kite, carried);
    expect(line).toContain("(the lots carried from an earlier session and today's buys)");
    expect(line).not.toContain("(all of today's buys");
  });
});
