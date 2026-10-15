import {describe, expect, it} from 'vitest';
import {kitePositionLine, kiteReconcile} from '../components/personal-v2/model.js';

// T-796 (user 15 Oct 12:50 / 13:05 "values are totally off"): Kite's Positions tab averages every buy of the day and its
// P&L includes lots already sold; its last_price also lags the tick stream (205.20 vs a fresh quote of 200.65), so a
// reconcile must price both sides at the same live price. Figures from the live reads.
const KITE = {net: [
  {tradingsymbol: 'NIFTY26O1922900CE', quantity: 130, average_price: 169.4, buy_quantity: 195, sell_quantity: 65, last_price: 205.2, pnl: 1859, overnight_quantity: 0},   // 65 x 126.40 - 195 x 169.40 + 130 x 205.20
  {tradingsymbol: 'NIFTY26O1922650CE', quantity: 0, average_price: 0, buy_quantity: 260, sell_quantity: 260, last_price: 383.8, pnl: 17069, overnight_quantity: 0},
]};
// MIA: closed 22650 leg +17,069; closed 22900 leg -1,153.75; open 22900 leg 130 @ 182.025 at the live 198.25
const MIA = {day: {realised: 17069 - 1153.75, total: 99999},   // total is the Tracker's own (older) price: not used
  items: [{tradingsymbol: 'NIFTY26O1922900CE', status: 'OPEN', side: 'BUY', quantity: 130, avg_price: 182.025, ltp: 198.25}]};

describe('T-796 Kite reconcile', () => {
  it("prices Kite's open quantity at MIA's live price, so equal fills reconcile exactly", () => {
    const r = kiteReconcile(KITE, MIA);
    expect(r.bySymbol.NIFTY26O1922900CE.pnl).toBeCloseTo(1859 + 130 * (198.25 - 205.2));   // 955.5
    expect(r.state).toBe('match');
    expect(r.text).toBe('Reconcile: Kite ₹18,025 · MIA ₹18,025 · match');
  });

  it('calls a real difference in fills a MISMATCH (the old 2% tolerance hid ₹1,372)', () => {
    const r = kiteReconcile(KITE, {...MIA, day: {realised: MIA.day.realised - 1372}});
    expect(r.state).toBe('mismatch');
    expect(r.text).toBe('Reconcile: Kite ₹18,025 · MIA ₹16,653 · MISMATCH (Δ ₹1,372)');
  });

  it('says not comparable when a position was carried, and unavailable without data', () => {
    expect(kiteReconcile({net: [{...KITE.net[0], overnight_quantity: 65}]}, MIA).state).toBe('not-comparable');
    expect(kiteReconcile(null, MIA).text).toBe('Reconcile: UNAVAILABLE');
    expect(kiteReconcile(KITE, {items: []}).state).toBe('unavailable');
    expect(kiteReconcile(KITE, {day: {total: 5}, items: [{tradingsymbol: 'X', status: 'OPEN'}]}).miaTotal).toBe(5);   // no live price: Tracker total
  });

  it("shows Kite's own position figures beside the open leg, labelled with their basis", () => {
    const kite = kiteReconcile(KITE, MIA);
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922900CE'}))
      .toBe("Kite position: average ₹169.40, P&L +₹955.50 at the live price (all of today's buys; includes 65 sold today). MIA shows the lots still open (FIFO).");
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922650CE'})).toBeNull();
    expect(kitePositionLine(null, {tradingsymbol: 'NIFTY26O1922900CE'})).toBeNull();
  });
});
