// T-2389 (owner 30 Oct 08:20: "my equity trade from yesterday is showing as open trade"): a delivery (CNC) sale of
// shares held is a closed "sold from holdings" record from the Tracker (close_kind SOLD_FROM_HOLDINGS), and the server's
// Holdings rows carry sold-not-settled shares apart (soldQuantity / soldSettlesOn), never as held. Live 29-30 Oct shape
// (JPL: 6 held at 1119, sold at 1420). Old code: NO STOP + REVIEW READY on the row, and "6 shares" on Holdings.
import { describe, expect, it } from 'vitest';
import { isHoldingsSale, rowChip, rowView } from '../components/personal/model.js';
import { mapKiteHoldings, soldText } from '../components/portfolio/model.js';
import DESK_FMT from '../lib/desk-logic/desk-format.js';

const NOW = Date.parse('2026-10-29T05:00:00Z');   // 10:30 IST, fixed clock
const SALE = { id: 'de2f56b38fe9', tradingsymbol: 'JPL', name: 'JPL', kind: 'EQUITY', product: 'CNC', side: 'BUY',
  close_kind: 'SOLD_FROM_HOLDINGS', entry_at: null, exit_at: '2026-10-29T04:45:00+00:00', carried: true, stop: null,
  gross_since_entry: 1806, net_since_entry: 1790.12,
  review: { verdict: 'NOT_A_TRADE', broken: [], checks: [{ id: 'holdings', label: 'Sale from your holdings', status: 'N/A',
    detail: 'shares you held, sold today: no trade entry, stop or plan to check' }], learn: 'A sale from your holdings: no trade rules apply.' } };

describe('T-2389 a sale from holdings on Trades and the Desk', () => {
  it('is a closed sale, never NO STOP or a rule review to do', () => {
    expect(isHoldingsSale(SALE)).toBe(true);
    expect(rowChip({ kind: 'closed', p: SALE }, { now: NOW })).toEqual({ word: 'SOLD FROM HOLDINGS', tier: 'info', why: 'holdingsSale' });
    const view = rowView({ kind: 'closed', p: SALE }, { now: NOW });
    expect(view.metricValue).toBe(1790.12);
    expect(view.sub).toBe('sold from holdings 10:15 · net');
    expect(DESK_FMT.reviewLines(SALE.review).badge).toEqual({ text: 'SOLD FROM HOLDINGS', tone: 'mute' });
  });

  it('a closed trade of any other kind keeps its own chip', () => {
    expect(rowChip({ kind: 'closed', p: { ...SALE, close_kind: null } }, { now: NOW }).word).toBe('NO STOP');
  });
});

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
