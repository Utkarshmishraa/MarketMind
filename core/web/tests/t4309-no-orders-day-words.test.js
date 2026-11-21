// T-4309 item 7 (live review 20 Nov 2026, Account A: futures carried, no order that day): the day tiles said "worked out from
// your fills" and "M2M from your fills · no orders today, so no charges" for a figure that is the open positions' move since the
// last close (there were no fills), and the Open P&L tile (+1.17 L) did not say it is from the entry price beside the day's
// +47,046. With no order today the words say what the figure is. Old code: the fills wording in both places, no line on Open P&L.
import {describe, expect, it} from 'vitest';
import {afterSource, dayBridge, m2mSource, totalsKpis} from '../lib/trade-totals';

// T-4309 item 2 (live review 20 Nov: three day figures at the top, only the last one explained): one line bridges the two that differ.
describe('T-4309 item 2 the bridge between the day figures', () => {
  const today = {net: 41748, after_charges: 42931, m2m: 46750, charges: 3819, is_today: true};
  it('names both figures, how far apart they are and why', () => {
    const [line] = dayBridge({state: 'ok', today});
    expect(line).toMatch(/^Net P&L from entry \+₹41,748 is ₹1,183 less than After charges \+₹42,931: a position carried over/);
    expect(dayBridge({state: 'ok', today: {...today, net: 50000}})[0]).toMatch(/is ₹7,069 more than After charges/);
  });
  it('says nothing when the figures agree, one is not known, or the day is not today', () => {
    expect(dayBridge({state: 'ok', today: {...today, net: 42931}})).toEqual([]);
    expect(dayBridge({state: 'ok', today: {...today, after_charges: null}})).toEqual([]);
    expect(dayBridge({state: 'ok', today: {...today, is_today: false}})).toEqual([]);
    expect(dayBridge(null)).toEqual([]);
  });
  it('under Both each account has its own named line', () => {
    const lines = dayBridge({state: 'ok', accounts: [{account: {label: 'Account A'}, today}, {account: {label: 'Account B'}, today: {...today, net: 42931}}]});
    expect(lines).toHaveLength(1);
    expect(lines[0].startsWith('Account A: Net P&L from entry')).toBe(true);
  });
});

describe('T-4309 item 7 day figures with no order today', () => {
  it('a day move worked out with no order today is the open positions\' move, not fills', () => {
    expect(m2mSource({m2m: 47046, m2m_source: 'fills', charges: 0})).toBe("the open positions' move since the last close (Kite m2m not read)");
    expect(afterSource({after_charges: 47046, m2m_source: 'fills', charges: 0}))
      .toBe('Day move of the open positions, not from fills · no orders today, so no charges');
  });

  it('with orders today, or from Kite, the words are unchanged', () => {
    expect(m2mSource({m2m: 320, m2m_source: 'fills', charges: 12})).toBe('worked out from your fills (Kite m2m not read)');
    expect(m2mSource({m2m: 320, m2m_source: 'kite'})).toBe('from Kite');
    expect(afterSource({after_charges: 5, m2m_source: 'fills', charges: 10})).toMatch(/^M2M from your fills less/);
    expect(afterSource({after_charges: 47045.75, m2m_source: 'kite', charges: 0})).toBe('Kite M2M · no orders today, so no charges');
  });

  it('the Open P&L tile says it is since entry, beside the day move tiles', () => {
    const part = {state: 'ok', today: {net: 100, open: 117000, trades: 0, m2m: 47046, m2m_source: 'fills', charges: 0, after_charges: 47046},
      week: {net: 5, trades: 1}};
    const open = totalsKpis(part).find(k => k.id === 'open');
    expect(open.change).toBe('since entry');
    expect(totalsKpis({state: 'ok', today: {net: 100, open: null}, week: {net: 5}}).find(k => k.id === 'open').change).toBeUndefined();
  });
});
