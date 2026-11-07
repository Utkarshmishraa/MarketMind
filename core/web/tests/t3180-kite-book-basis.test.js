import {describe, expect, it} from 'vitest';
import {bookedWords, figuresDay, kiteReconcile, rowView, stripFigures} from '../components/personal/model.js';
import {tradesKpis} from '../components/personal/trades-kpis.jsx';
import {mergeLivePrices} from '../components/personal/live-prices.js';
import {openSentence} from '../components/personal/plain.js';

// T-3177 (owner Sat 7 Nov 07:15): Kite after its morning reset +29,073; Trades "Open P&L +1.18 L", rows +49,306 and +51,614,
// header "Today", "Check against Kite: match". The owner's two part-exited legs; the other six agree with Kite.
const leg = (id, tradingsymbol, quantity, avg_price, ltp, open_pnl, booked_today, gross_since_entry) => ({id, tradingsymbol,
  status: 'OPEN', side: 'BUY', quantity, avg_price, ltp, open_pnl, booked_today, booked_earlier: 0, gross_since_entry});
const A = leg('a', 'NIFTY26NOV24800CE', 65, 370.2, 447, 4992, 44313.75, 49305.75);
const B = leg('b', 'BANKNIFTY26NOV58000CE', 30, 1129.35, 1375, 7369.5, 44244, 51613.5);
const SIX = leg('c', 'SIX', 1, 0, 16711.75, 16711.75, 0, 16711.75);
const FRIDAY = {date: '2026-11-07', view: {session: '2026-11-06', is_today: false, words: 'Fri 6 Nov', price_basis: 'Fri 6 Nov close', price_time: 'read Sat 01:32'},
  kite_book: {session: '2026-11-06', booked: 88557.75 + 25947, gross: 143578, open: 29073.25}};
const MORNING = Date.parse('2026-11-07T07:15:00+05:30');

// the broker's kept answer of Sat 01:32: Friday's book, with the sales
const FRIDAY_KITE = {kept: true, book_current: false, book_session: '2026-11-06', as_of: '2026-11-06T20:02:23+00:00',
  net: [{tradingsymbol: A.tradingsymbol, quantity: 65, pnl: 49305.75, last_price: 447}, {tradingsymbol: 'OTHERS', quantity: 0, pnl: 94272.25, last_price: 1}]};

describe('T-3177 open figure', () => {
  it('Open P&L is the open lots: +29,073.25, not +1.18 L', () => {
    const s = stripFigures({day: FRIDAY, positions: [A, B, SIX], sync: {last_ok_sync_at: '2026-11-07T01:40:00Z'}, now: MORNING, market: {closed: true}});
    expect(s.open.value).toBeCloseTo(29073.25);
    expect(s.view.words).toBe('Fri 6 Nov');
    expect(s.pricesRead).toBe('Prices: Fri 6 Nov close · read Sat 01:32');
  });

  it('a row shows the open figure and says the sold lots in words, for every side', () => {
    const v = rowView({kind: 'open', p: A}, {now: MORNING, strip: {view: FRIDAY.view}});
    expect(v.metricValue).toBe(4992);
    expect(v.card.booked).toBe('booked ₹44,314 earlier');
    const short = {...A, side: 'SELL', open_pnl: -300, booked_today: -400};
    expect(rowView({kind: 'open', p: short}, {now: MORNING, strip: {view: {is_today: true}}}).metricValue).toBe(-300);
    expect(openSentence(A)).toContain('₹4,992');
  });

  it('in session the booked words split today from earlier sessions; nothing booked says nothing', () => {
    expect(bookedWords({booked_today: 3894, booked_earlier: 44313.75}, {is_today: true})).toBe('booked ₹3,894 today, ₹44,314 earlier');
    expect(bookedWords({booked_today: 0, booked_earlier: 0}, {is_today: true})).toBe('');
    expect(bookedWords({booked_today: 3894, booked_earlier: 100}, {is_today: false})).toBe('booked ₹3,994 earlier');
  });

  it('a live price moves the open figure', () => {
    const merged = mergeLivePrices({items: [A]}, {items: [{id: 'a', ltp: 450, pnl: 5187, unrealised: 5187}]});
    expect(merged.items[0].open_pnl).toBe(5187);
  });
});

describe('T-3177 the session the figures belong to', () => {
  it("names Friday on Saturday and on Monday before the open, and today's figures Today", () => {
    expect(figuresDay(FRIDAY.view)).toBe('Fri 6 Nov');
    expect(figuresDay({is_today: true, words: 'Mon 9 Nov'})).toBe('Today');
    expect(figuresDay(null)).toBe('Today');   // nothing sent: the page's plain tab name, no date of its own
    const net = strip => tradesKpis({day: FRIDAY, strip, lanes: {open: []}}).find(k => k.id === 'net').label;
    expect(net({view: FRIDAY.view})).toBe('Net · Fri 6 Nov');
    expect(net({view: {is_today: true}})).toBe('Net today');
  });
});

describe('T-3177 check against Kite', () => {
  it("never says match on a kept answer past its session's day: the 07:15 Saturday page", () => {
    const r = kiteReconcile(FRIDAY_KITE, {day: FRIDAY, items: [A, B, SIX]}, {now: MORNING});
    expect(r.state).toBe('not-comparable');
    expect(r.short).toBeUndefined();
    expect(r.text).toContain('Kite not read since');
    expect(r.text).toContain('01:32');
  });

  it('the kept answer of the session evening is compared, sales included (the verified 1,43,578 total)', () => {
    const kite = {...FRIDAY_KITE, book_current: true, net: [{tradingsymbol: 'ALL', quantity: 0, pnl: 143578, last_price: 1}]};
    const r = kiteReconcile(kite, {day: {open_legs: 3, kite_book: {booked: 143578 - 29073.25}}, items: [A, B, SIX]}, {now: MORNING});
    expect(r.state).toBe('match');
    expect(r.miaTotal).toBeCloseTo(143578);
  });

  it('a read of the reset book matches the open lots', () => {
    const kite = {kept: false, book_current: true, net: [{tradingsymbol: A.tradingsymbol, quantity: 65, pnl: 4992, last_price: 447},
      {tradingsymbol: B.tradingsymbol, quantity: 30, pnl: 7369.5, last_price: 1375}, {tradingsymbol: 'SIX', quantity: 1, pnl: 16711.75, last_price: 16711.75}]};
    const r = kiteReconcile(kite, {day: {kite_book: {session: '2026-11-09', booked: 0, gross: 29073.25}}, items: [A, B, SIX]}, {now: MORNING});
    expect(r.state).toBe('match');
    expect(r.kiteTotal).toBeCloseTo(29073.25);
    expect(r.miaTotal).toBeCloseTo(29073.25);
  });

  it('in session a part exit reconciles: booked in the book + open lots', () => {
    const open = {...A, quantity: 35, open_pnl: 2688, booked_today: 3894, booked_earlier: 44313.75};
    const kite = {kept: false, book_current: true, net: [{tradingsymbol: A.tradingsymbol, quantity: 35, pnl: 6582, last_price: 447}]};
    const r = kiteReconcile(kite, {day: {kite_book: {booked: 3894, gross: 6582}}, items: [open]}, {now: MORNING});
    expect(r.state).toBe('match');
    expect(r.miaTotal).toBeCloseTo(6582);
  });

  it('a stale book on the old figure would be a mismatch, said with the gap', () => {
    const kite = {kept: false, book_current: true, net: [{tradingsymbol: A.tradingsymbol, quantity: 65, pnl: 4992, last_price: 447}]};
    const r = kiteReconcile(kite, {day: {kite_book: {booked: 44313.75}}, items: [A]}, {now: MORNING});
    expect(r.state).toBe('mismatch');
  });
});
