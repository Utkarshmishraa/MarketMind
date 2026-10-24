import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

// T-1813: the Review card's trade R is the Tracker's (personal_trades.closed_r, passed through by /personal/closed). Before,
// closedTrackerReview computed its own from your stop first and the first entry, so a leg whose user stop differs from the
// MIA rule stop showed a different R on the Desk than on Trades.
const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');

const LEG = {id: 'a', side: 'BUY', quantity: 75, lot_size: 75, avg_price: 100, anchor_entry: 98, exit_price: 130,
  levels: {stop: 90}, user_plan: {initial_stop: 95, entry_at_set: 99}, pnl_contract: 'TRACKER_PNL_CONTRACT_V1',
  gross_since_entry: 2250, charges_since_entry: 50, net_since_entry: 2200,
  opened_at: '2026-10-23T04:00:00Z', closed_at: '2026-10-23T05:00:00Z',
  r_multiple: 3, r_gross: 3, r_net: 2.93, r_basis: 'R-multiple of the trade\'s own risk', r_stop: 90, r_stop_source: 'MIA_RULE',
  r_anchor: 100, risk_per_unit: 10};
const rLine = rv => rv.lines.find(l => l.k === 'Trade R').v;

describe('closedTrackerReview trade R (T-1813)', () => {
  it('shows the Tracker R and stop, not a browser formula from your own stop', () => {
    const rv = REVIEW.closedTrackerReview(LEG, {candles: null});
    expect(rv.tradeR).toBe(3);
    expect(rv.rNet).toBe(2.93);
    expect(rv.stop0).toBe(90);
    expect(rLine(rv)).toContain('R-multiple +3.00 gross');
    expect(rLine(rv)).toContain('the MIA rule stop at entry');
  });

  it('a record without the Tracker R is UNAVAILABLE, never computed here', () => {
    const {r_multiple, r_gross, r_net, ...rest} = LEG;
    const rv = REVIEW.closedTrackerReview(rest, {candles: null});
    expect(rv.tradeR).toBeNull();
    expect(rLine(rv)).toContain('UNAVAILABLE');
  });
});
