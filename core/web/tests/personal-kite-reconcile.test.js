import {describe, expect, it} from 'vitest';
import {kiteBreakdown, kitePositionLine, kiteReconcile} from '../components/personal/model.js';

// T-796 (user 15 Oct 12:50 / 13:05 "values are totally off"): Kite's Positions tab averages every buy of the day and its
// P&L includes lots already sold; its last_price also lags the tick stream (205.20 vs a fresh quote of 200.65), so a
// reconcile must price both sides at the same live price. Figures from the live reads.
const KITE = {net: [
  {tradingsymbol: 'NIFTY26O1922900CE', quantity: 130, average_price: 169.4, buy_quantity: 195, sell_quantity: 65, last_price: 205.2, pnl: 1859, overnight_quantity: 0},   // 65 x 126.40 - 195 x 169.40 + 130 x 205.20
  {tradingsymbol: 'NIFTY26O1922650CE', quantity: 0, average_price: 0, buy_quantity: 260, sell_quantity: 260, last_price: 383.8, pnl: 17069, overnight_quantity: 0},
]};
// MIA: closed 22650 leg +17,069; closed 22900 leg -1,153.75; open 22900 leg 130 @ 182.025 at the live 198.25
// T-2260: MIA's side is the day net (each leg from its own average price); its gross is the Tracker's own (older) price: not used
const MIA = {day: {kite_book: {booked: 17069 - 1153.75, gross: 99999}, realised: -5555, total: -5555},   // previous-close view: never used
  items: [{tradingsymbol: 'NIFTY26O1922900CE', status: 'OPEN', side: 'BUY', quantity: 130, avg_price: 182.025, ltp: 198.25}]};

describe('T-796 Kite reconcile', () => {
  it("prices Kite's open quantity at MIA's live price, so equal fills reconcile exactly", () => {
    const r = kiteReconcile(KITE, MIA);
    expect(r.bySymbol.NIFTY26O1922900CE.pnl).toBeCloseTo(1859 + 130 * (198.25 - 205.2));   // 955.5
    expect(r.state).toBe('match');
    expect(r.text).toBe('Reconcile: Kite ₹18,025 · MarketMind ₹18,025 · match');
    expect(r.short).toBe('Reconcile: match');
  });

  it('calls a real difference in fills a MISMATCH (the old 2% tolerance hid ₹1,372)', () => {
    const r = kiteReconcile(KITE, {...MIA, day: {kite_book: {booked: MIA.day.kite_book.booked - 1372}}});
    expect(r.state).toBe('mismatch');
    expect(r.text).toBe('Reconcile: Kite ₹18,025 · MarketMind ₹16,653 · MISMATCH (Δ ₹1,372)');
    expect(r.short).toBe('Reconcile: Δ ₹1,372');   // the pill's words: the gap, never cut (live 23 Oct)
  });

  // T-3043 (live 6 Nov footer "Δ ₹14,600"): M&M 3150 CE, 400 bought at 62, 200 sold at 135, 200 open at 124.75. Kite's
  // P&L counts the lots sold; T-3177: the part exit is in kite_book.booked, with the closed legs
  it("counts the lots already sold from a leg that is still open, as Kite's P&L does", () => {
    const kite = {net: [{tradingsymbol: 'MM26NOV3150CE', quantity: 200, average_price: 62, buy_quantity: 400, sell_quantity: 200, last_price: 124.75, pnl: 27150, overnight_quantity: 0}]};
    const mine = {day: {kite_book: {booked: 14600, gross: 27150}}, items: [{tradingsymbol: 'MM26NOV3150CE', status: 'OPEN', side: 'BUY', quantity: 200, avg_price: 62, ltp: 124.75, booked_today: 14600}]};
    const r = kiteReconcile(kite, mine);
    expect(r.miaTotal).toBe(27150);                       // old: 12,550, "Δ ₹14,600"
    expect(r.state).toBe('match');
    expect(kiteBreakdown(r, mine).rows.map(row => row.symbol)).toEqual(['MM26NOV3150CE']);   // old: also an "Unallocated" row
  });

  // T-825 (16 Oct 06:15 IST: "Kite ₹15,100 · MIA ₹0 · MISMATCH" before the open): only the same session is compared
  const AT_0615 = Date.parse('2026-10-16T00:45:00Z');   // 06:15 IST
  const AT_1030 = Date.parse('2026-10-16T05:00:00Z');   // 10:30 IST
  const YESTERDAY = {net: [{tradingsymbol: 'APOLLOHOSP26OCT8000CE', quantity: 0, buy_quantity: 125, sell_quantity: 125, pnl: 15100, overnight_quantity: 0}]};
  const TODAY_EMPTY = {day: {date: '2026-10-16', trades: 0, open_legs: 0, realised: 0, total: 0, kite_book: {booked: 0, gross: 0}}, items: []};

  const viewed = (view, session = '2026-10-16') => ({...TODAY_EMPTY, day: {...TODAY_EMPTY.day, view, kite_book: {...TODAY_EMPTY.day.kite_book, session}}});
  const BEFORE_OPEN = {session: '2026-10-15', is_today: false, words: 'Thu 15 Oct'};

  it("before the open Kite's previous-session rows are not compared with today's empty day (no false MISMATCH)", () => {
    const r = kiteReconcile(YESTERDAY, viewed(BEFORE_OPEN), {at: AT_0615});
    expect(r.state).toBe('not-comparable');
    expect(r.text).toBe('Reconcile: from the open');
    expect(r.title).toMatch(/previous session's closed positions/);
    expect(kiteReconcile(YESTERDAY, viewed({session: '2026-10-16', is_today: true}), {at: AT_1030}).state).toBe('mismatch');   // after the open it is real
  });
  it('T-3178: the session owner says when, not a clock here: 09:05 before the open stays not compared', () => {
    const at0905 = Date.parse('2026-10-16T03:35:00Z');   // old code: past its 09:00 rule, a false MISMATCH until 09:15
    expect(kiteReconcile(YESTERDAY, viewed(BEFORE_OPEN), {at: at0905}).text).toBe('Reconcile: from the open');
  });
  it("T-3178: a book still on the page's session is compared at any hour (old code: not compared before 09:00)", () => {
    const friday = {day: {date: '2026-10-16', trades: 0, open_legs: 0, view: BEFORE_OPEN, kite_book: {session: '2026-10-15', booked: 15100, gross: 15100}}, items: []};
    expect(kiteReconcile(YESTERDAY, friday, {at: AT_0615}).state).toBe('match');
  });

  it('a failed latest read or a read from another day is never compared', () => {
    const failed = kiteReconcile(KITE, {...MIA, day: {...MIA.day, date: '2026-10-16'}}, {at: AT_0615 - 7200000, error: 'HTTP 503'});
    expect(failed.state).toBe('not-comparable');
    expect(failed.text).toBe('Reconcile: Kite not read now');
    expect(failed.title).toMatch(/HTTP 503.*last good read was at 04:15/);
    const other = kiteReconcile(KITE, {...MIA, day: {...MIA.day, date: '2026-10-16'}}, {at: Date.parse('2026-10-15T10:00:00Z')});
    expect(other.state).toBe('not-comparable');
    expect(other.title).toMatch(/2026-10-15.*2026-10-16/);
  });

  it('T-2260: a carried position is compared (both sides from the buy average), unavailable without data', () => {
    expect(kiteReconcile({net: [{...KITE.net[0], overnight_quantity: 65}, KITE.net[1]]}, MIA).state).toBe('match');
    expect(kiteReconcile(null, MIA).text).toBe('Reconcile: not available');
    expect(kiteReconcile(KITE, {items: []}).state).toBe('unavailable');
    expect(kiteReconcile(KITE, {day: {total: 7, kite_book: {gross: 5}}, items: [{tradingsymbol: 'X', status: 'OPEN'}]}).miaTotal).toBe(5);   // no live price: the book's gross
  });

  it("shows Kite's own position figures beside the open leg, labelled with their basis", () => {
    const kite = kiteReconcile(KITE, MIA);
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922900CE'}))
      .toBe("Kite position: average ₹169.40, P&L +₹955.50 at the live price (all of today's buys; includes 65 sold today). MarketMind shows the lots still open (oldest lots sold first).");
    expect(kitePositionLine(kite, {tradingsymbol: 'NIFTY26O1922650CE'})).toBeNull();
    expect(kitePositionLine(null, {tradingsymbol: 'NIFTY26O1922900CE'})).toBeNull();
  });
});


describe('T-805 per-contract breakdown', () => {
  const twice = 'NIFTY26O1923000PE';
  const body = {...MIA, as_of: '2026-10-15T07:22:00Z', items: [...MIA.items,
    {id:'closed22900', tradingsymbol: KITE.net[0].tradingsymbol, status:'CLOSED', quantity:65, avg_price:144.15, realised:-1153.75},
    {id:'closed22650', tradingsymbol: KITE.net[1].tradingsymbol, status:'CLOSED', quantity:260, avg_price:318.15, realised:17069},
    // SIMULATED two round trips in the same contract, to guard against collapsing legs by symbol.
    {id:'pe1', tradingsymbol:twice, status:'CLOSED', quantity:65, avg_price:100, realised:650},
    {id:'pe2', tradingsymbol:twice, status:'CLOSED', quantity:65, avg_price:120, realised:-650}]};
  const kite = {net:[...KITE.net, {tradingsymbol:twice, quantity:0, buy_quantity:130, sell_quantity:130, pnl:0}]};
  it('explains the 15 Oct figures, keeps both 23000 PE legs and sums to the pill', () => {
    const reconcile = kiteReconcile(kite, body), b = kiteBreakdown(reconcile, body);
    expect(b.rows).toHaveLength(3);
    expect(b.rows[0].kitePnl).toBeCloseTo(955.5);
    expect(b.rows[0].miaPnl).toBeCloseTo(955.5);
    expect(b.rows[0].explanation).toContain('all 195 units bought today; includes 65 sold today');
    expect(b.rows[0].explanation).toContain('182.03');
    expect(b.rows.find(r => r.symbol === twice).legs.map(l => l.pnl)).toEqual([650, -650]);
    expect(b.rows.reduce((sum,r) => sum+r.kitePnl,0)).toBeCloseTo(reconcile.kiteTotal);
    expect(b.rows.reduce((sum,r) => sum+r.miaPnl,0)).toBeCloseTo(reconcile.miaTotal);
    expect(b.miaTotal).toBeCloseTo(18024.5);
    expect(b.difference).toBe(0);
  });
  it('labels missing leg allocations rather than fabricating contract P&L', () => {
    const r = kiteReconcile(KITE, MIA), b = kiteBreakdown(r, MIA);
    expect(b.rows.at(-1).symbol).toBe('Unallocated day P&L');
    expect(b.rows.at(-1).miaPnl).toBeCloseTo(15915.25);
    expect(b.rows.reduce((sum,r) => sum+r.miaPnl,0)).toBeCloseTo(r.miaTotal);
    expect(kiteBreakdown(null, null)).toMatchObject({rows:[], kiteTotal:null, miaTotal:null});
  });
  it('does not assign historical closes to today or silently invent unknown leg inputs', () => {
    const extra = {id:'old',tradingsymbol:'OLD',status:'CLOSED',closed_at:'2026-10-14T07:00:00Z',realised:999};
    expect(kiteBreakdown(kiteReconcile(kite, body), {...body,items:[...body.items,extra]}).rows.some(r => r.symbol === 'OLD')).toBe(false);
    const unknown = kiteBreakdown({bySymbol:{},miaTotal:5,kiteTotal:0}, {items:[{tradingsymbol:'X',status:'OPEN'}]});
    expect(unknown.rows[0].legs[0].pnl).toBeNull();
    expect(unknown.rows.at(-1).miaPnl).toBe(5);
  });

  it('names carried units as carried and uses a readable contract name', () => {
    const symbol = 'NIFTY26NOV22500CE';
    const kite = {net: [{tradingsymbol: symbol, quantity: 130, average_price: 120, buy_quantity: 0, sell_quantity: 0,
      last_price: 125, pnl: 650, overnight_quantity: 130}]};
    const positions = {items: [{tradingsymbol: symbol, status: 'OPEN', side: 'BUY', quantity: 130, avg_price: 120, ltp: 125}]};
    const breakdown = kiteBreakdown(kiteReconcile(kite, positions), positions);
    expect(breakdown.rows[0].name).toBe('NIFTY NOV 22500 CE');
    expect(breakdown.rows[0].explanation).toContain('130 units carried from an earlier session');
    expect(breakdown.rows[0].explanation).not.toContain('bought today');
  });
});
