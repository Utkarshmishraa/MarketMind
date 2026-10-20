// T-1139: a refresh that misses index prices keeps the last good rows in place (no blank-and-back flicker).
import { describe, expect, it } from 'vitest';
import { keepLastIndices } from '../components/market-insight/v2/model';

const good = { source: 'KITE_LIVE', indices: [
  { symbol: 'NIFTY', last: 25010.5, timestamp: '10:05:00' }, { symbol: 'BANKNIFTY', last: 56100, timestamp: '10:05:00' }],
  vix: { current: 11.2 }, breadth: { advances: 30, declines: 19, constituents_quoted: 49 } };

describe('T-1139 keepLastIndices', () => {
  it('an empty refresh keeps every row, VIX and breadth, and says values were kept', () => {
    const out = keepLastIndices(good, { source: 'KITE_LIVE', indices: [], vix: { current: null }, breadth: { constituents_quoted: 0 } });
    expect(out.indices.map(r => [r.symbol, r.last, r.kept])).toEqual([['NIFTY', 25010.5, true], ['BANKNIFTY', 56100, true]]);
    expect(out.vix.current).toBe(11.2);
    expect(out.breadth.advances).toBe(30);
    expect(out.refresh_gap).toMatch(/kept/);
  });
  it('a row without a price keeps its last row and old timestamp; priced rows update; order stays', () => {
    const out = keepLastIndices(good, { ...good, indices: [{ symbol: 'BANKNIFTY', last: 56150, timestamp: '10:05:05' }, { symbol: 'NIFTY', last: null, timestamp: '' }] });
    expect(out.indices.map(r => [r.symbol, r.last, r.timestamp, Boolean(r.kept)])).toEqual([['NIFTY', 25010.5, '10:05:00', true], ['BANKNIFTY', 56150, '10:05:05', false]]);
  });
  it('a complete refresh passes through unchanged and the first load is never altered', () => {
    const next = { ...good, indices: [{ symbol: 'NIFTY', last: 25011 }, { symbol: 'BANKNIFTY', last: 56101 }] };
    expect(keepLastIndices(good, next).refresh_gap).toBeUndefined();
    expect(keepLastIndices(null, { indices: [] })).toEqual({ indices: [] });
  });
});

import { keepLastList } from '../components/market-insight/v2/model';

describe('T-1139 keepLastList (OI, ATM signals, option chain)', () => {
  const prev = { atm_strike: 25000, strike_comparison: [{ strike: 25000, ce_oi: 1 }] };
  it('an empty main list keeps the last good payload and marks it', () => {
    const out = keepLastList(prev, { atm_strike: 25000, strike_comparison: [] }, 'strike_comparison');
    expect(out.strike_comparison).toEqual(prev.strike_comparison);
    expect(out.refresh_gap).toMatch(/last values kept/);
  });
  it('a non-empty refresh and a first load pass through unchanged', () => {
    const next = { strike_comparison: [{ strike: 25050, ce_oi: 2 }] };
    expect(keepLastList(prev, next, 'strike_comparison')).toBe(next);
    expect(keepLastList(undefined, { strike_comparison: [] }, 'strike_comparison')).toEqual({ strike_comparison: [] });
  });
});
