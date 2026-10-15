import {describe, expect, it} from 'vitest';
import {kitePositionLine, kiteReconcile} from '../components/personal-v2/model.js';

// T-796 (user 15 Oct 12:50 "Trades values are completely mismatching"): figures from the live 12:52 reads.
const KITE = {net: [
  {tradingsymbol: 'NIFTY26O1922900CE', quantity: 130, average_price: 169.4, buy_quantity: 195, sell_quantity: 65, pnl: -234, overnight_quantity: 0},
  {tradingsymbol: 'NIFTY26O1922850CE', quantity: 130, average_price: 202.3333, buy_quantity: 195, sell_quantity: 65, pnl: -383.5, overnight_quantity: 0},
  {tradingsymbol: 'NIFTY26O1922650CE', quantity: 0, average_price: 0, buy_quantity: 260, sell_quantity: 260, pnl: 17069, overnight_quantity: 0},
  {tradingsymbol: 'ATHERENERG26OCT1440PE', quantity: 0, average_price: 0, buy_quantity: 375, sell_quantity: 375, pnl: -2625, overnight_quantity: 0},
]};

describe('T-796 Kite reconcile', () => {
  it('compares the day totals and calls a price-timing gap a match', () => {
    const r = kiteReconcile(KITE, {day: {total: 13900}});
    expect(r.kiteTotal).toBeCloseTo(13826.5);
    expect(r.state).toBe('match');
    expect(r.text).toBe('Reconcile: Kite ₹13,827 · MIA ₹13,900 · match (Δ ₹74)');
  });

  it('flags a gap larger than price timing as a MISMATCH', () => {
    const r = kiteReconcile(KITE, {day: {total: 9000}});
    expect(r.state).toBe('mismatch');
    expect(r.text).toMatch(/MISMATCH \(Δ ₹4,827\)/);
  });

  it('says not comparable when a position was carried, and unavailable without data', () => {
    expect(kiteReconcile({net: [{...KITE.net[0], overnight_quantity: 65}]}, {day: {total: 1}}).state).toBe('not-comparable');
    expect(kiteReconcile(null, {day: {total: 1}}).text).toBe('Reconcile: UNAVAILABLE');
    expect(kiteReconcile(KITE, {day: {}}).state).toBe('unavailable');
  });

  it("shows Kite's own position figures beside the open leg, labelled with their basis", () => {
    const kite = kiteReconcile(KITE, {day: {total: 13900}});
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922900CE'}))
      .toBe("Kite position: average ₹169.40, P&L −₹234.00 (all of today's buys; includes 65 sold today). MIA shows the lots still open (FIFO).");
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922650CE'})).toBeNull();   // closed today: Kite has no average
    expect(kitePositionLine(null, {tradingsymbol: 'NIFTY26O1922900CE'})).toBeNull();
  });
});
