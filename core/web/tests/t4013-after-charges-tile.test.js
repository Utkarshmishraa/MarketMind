// T-4013 (owner 17 Nov 2026): Trades shows "Today after charges" (today's Kite M2M less today's charges, the trades
// service's figure) right after the M2M tile, for each account choice: A or B one tile, Both each account's own tile,
// named. A part not known shows the service's reason, never a number. Fails on the old code (no such tile).
import {describe, expect, it} from 'vitest';
import {AFTER_LABEL, afterSource, totalsKpis, TRADES_KPI_HELP} from '../lib/trade-totals';
import {shortKpiLabels} from '../components/trades/trades-extras.js';

const WEEK = {net: 900, trades: 5};
const today = over => ({net: 1200, open: 300, m2m: 650, m2m_source: 'kite', charges: 40, after_charges: 610, is_today: true, ...over});

describe('Today after charges tile', () => {
  it('sits after the M2M with the served figure and what it is made of', () => {
    const k = totalsKpis({state: 'ok', today: today(), week: WEEK});
    expect(k.map(t => t.id)).toEqual(['today', 'm2m', 'after', 'open', 'week']);
    const after = k.find(t => t.id === 'after');
    expect(after).toMatchObject({label: AFTER_LABEL, numeric: 610, help: TRADES_KPI_HELP.after});
    expect(after.change).toMatch(/^Kite M2M less ₹40/);
    expect(shortKpiLabels(k).find(t => t.id === 'after').label).toBe('Today after charges');
  });

  it('a part not known: the reason, never a number', () => {
    const k = totalsKpis({state: 'ok', today: today({charges: null, after_charges: null,
      after_charges_reason: "today's charges are not known (NIFTY call: charges unknown)"}), week: WEEK});
    const after = k.find(t => t.id === 'after');
    expect(after).toMatchObject({value: null, numeric: null, reason: "today's charges are not known (NIFTY call: charges unknown)"});
    expect(afterSource({after_charges: null})).toBeUndefined();
  });

  it('a move worked out from the fills says so', () => {
    expect(afterSource({after_charges: 5, m2m_source: 'fills', charges: 10})).toMatch(/^M2M from your fills less/);
  });

  it('Both: each account its own named tile, never one sum', () => {
    const block = (letter, label, after) => ({account: {id: letter, letter, label}, today: today({after_charges: after}), week: WEEK});
    const k = totalsKpis({state: 'ok', accounts: [block('a', 'Account A', -225.5), block('b', 'Account B (main)', 610)]});
    expect(k.filter(t => t.id.startsWith('after')).map(t => [t.id, t.label, t.numeric])).toEqual([
      ['after-a', `A: ${AFTER_LABEL}`, -225.5], ['after-b', `B: ${AFTER_LABEL}`, 610]]);   // T-3811: the account leads
  });

  it('off-market the label names the session', () => {
    const k = totalsKpis({state: 'ok', today: today({is_today: false, label: 'Mon 16 Nov'}), week: WEEK});
    expect(k.find(t => t.id === 'after')).toMatchObject({label: 'After charges · Mon 16 Nov', closed: true});
  });
});
