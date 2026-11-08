// T-2389 (owner 30 Oct 08:20: "my equity trade from yesterday is showing as open trade"): a delivery (CNC) sale of
// shares held is a closed "sold from holdings" record from the Tracker (close_kind SOLD_FROM_HOLDINGS), and the server's
// Holdings rows carry sold-not-settled shares apart (soldQuantity / soldSettlesOn), never as held. Live 29-30 Oct shape
// (JPL: 6 held at 1119, sold at 1420). Old code: NO STOP + REVIEW READY on the row, and "6 shares" on Holdings.
import { describe, expect, it } from 'vitest';
import { mapKiteHoldings, soldText } from '../components/portfolio/model.js';

// The closed row word "sold from holdings" is the trades service's (core/trades/view_parts.py closed_row, tested in
// core/trades/tests/test_trades_view.py); the Desk and the old Trades readers are deleted (owner 8-9 Nov 2026).
describe('T-2389 Holdings: sold, not settled', () => {
  it('counts only the shares held and says when the sold ones settle', () => {
    const { valued } = mapKiteHoldings([{ symbol: 'JPL', exchange: 'NSE', quantity: 0, soldQuantity: 6, soldSettlesOn: '2026-10-30',
      avgPrice: 1119, ltp: 1407.95, pnl: 0, dayChangePct: 0.5 }]);
    expect(valued[0].displayQuantity).toBe(0);
    expect(valued[0].sharesText).toBe('0 shares');
    expect(valued[0].soldText).toBe('sold 6, settles 30 Oct');
    expect(valued[0].marketValue).toBeNull();
  });

  it('an unknown settle day says so; nothing sold says nothing', () => {
    expect(soldText({ soldQuantity: 6, soldSettlesOn: null })).toBe('sold 6, not settled yet');
    expect(soldText({ soldQuantity: null })).toBe('');
    expect(soldText({ soldQuantity: 0 })).toBe('');
  });
});
