// T-2260 (owner 29 Oct 2026: "I am seeing 19603 as my P&L without 2650 contract note; the values on the board are
// wrong"): the Tracker's day net is on the broker's basis (DAY_NET_V2: every leg from its own entry / average price,
// closed_gross + open_gross = gross; the move from the previous close is the labelled `m2m` block). The Dashboard,
// Trades day net and Desk day read it since T-2113 V2; these are the remaining readers that still showed the day
// block's previous-close realised / unrealised / total: the Trades day line and realised / gross tiles, the Desk strip
// facts, the Kite reconcile (carried positions were "not comparable") and the manual journal day summary.
import { describe, expect, it } from 'vitest';
import { dayLine } from '../lib/personal-trades.js';
import M from '../lib/desk-logic/desk-model.js';
import { stripFigures } from '../components/personal/model.js';
import { dayFigures } from '../lib/day-summary.js';
import { kiteTodayView } from '../lib/journal-view.js';

const DAY_NET = { version: 'DAY_NET_V2', date: '2026-10-29', value: 2253.5, gross: 2424.5, closed_gross: 9574.5,
  open_gross: -7150, charges: 171, charges_closed: 171, charges_open: 0, legs: 3, open_legs: 1, reason: null,
  m2m: { label: "today's move from the previous close", gross: 10884.25, realised: 8284.25, unrealised: 2600, reason: null },
  basis: "Kite positions P&L (from each leg's entry) minus today's charges", source: 'Trade Tracker',
  as_of: '2026-10-29T09:30:00+00:00', stale: false, state: 'LIVE', label: 'live' };
// the day block's own realised / unrealised / total are the previous-close view (8,284.25 / 2,600 / 10,884.25)
const DAY = { date: '2026-10-29', trades: 2, open_legs: 1, realised: 8284.25, unrealised: 2600, total: 10884.25,
  closed_gross: 8284.25, day_net: DAY_NET };
const monitor = { as_of: '2026-10-29T09:30:05+00:00', closed_today: { day: DAY, items: [] } };

describe('T-2260 day net on the broker basis, every reader', () => {
  it('the Trades day line and the Desk strip read the day net, the previous-close move only as a labelled extra', () => {
    expect(dayLine(DAY)).toBe("2 closed · 1 open · realised +₹9,574.50 · open −₹7,150.00 · day +₹2,424.50 · today's move from the previous close +₹10,884.25");
    const sf = M.stripFacts({ monitor }, Date.parse('2026-10-29T09:31:00+00:00'), 'live');
    expect([sf.realised, sf.unrealised]).toEqual([9574.5, -7150]);
  });

  it('the Trades realised / gross tiles are since entry minus charges paid today; unknown stays unknown with its reason', () => {
    // live 29 Oct shape: a carried leg closed today (+11,108.50 from its average, +6,584.50 from yesterday's close) and
    // a leg opened and closed today
    const at = '2026-10-29T08:00:00Z', now = Date.parse('2026-10-29T10:00:00Z');
    const carried = { status: 'CLOSED', exit_at: at, gross_since_entry: 11108.5, pnl_today: 6584.5, charges_today: 120.4,
      net_today: 6464.1, charges_since_entry: 160.2, net_since_entry: 10948.3 };
    const opened = { status: 'CLOSED', exit_at: at, gross_since_entry: 507.5, pnl_today: 507.5, charges_today: 40.1,
      net_today: 467.4, charges_since_entry: 40.1, net_since_entry: 467.4 };
    const s = stripFigures({ day: {}, positions: [carried, opened], now });
    expect(s.gross.value).toBe(11616);                 // old: 7,092 (pnl_today, from yesterday's close)
    expect(s.charges.value).toBe(160.5);
    expect(s.realised.value).toBe(11455.5);
    const blind = stripFigures({ day: {}, positions: [{ ...carried, gross_since_entry: null, gross_since_entry_reason: 'no fills-based P&L' }, opened], now });
    expect(blind.realised.value).toBeNull();
    expect(blind.realised.sub).toMatch(/no fills-based P&L/);
    expect(stripFigures({ day: DAY, positions: null, now }).open.value).toBe(-7150);   // the day net's open, not 2,600
  });

  it('the manual journal day summary and its total read the day net, never the previous-close total', () => {
    const f = dayFigures(DAY);
    expect([f.total, f.realised, f.unrealised]).toEqual(['+₹2,424.50', '+₹9,574.50', '−₹7,150.00']);
    expect(kiteTodayView({ items: [], day: DAY }, { items: [] }).totals.pnl).toBe(2424.5);
  });
});
