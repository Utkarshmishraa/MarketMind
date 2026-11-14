// T-3459 (owner 13 Nov 2026: "i am getting alerts but they are mostly for stocks and there is no separation now for
// stock and options"): every alert row knows whether it is an options/F&O alert or a stock alert, and the Alert box
// shows All / Options / Stocks with counts. Fails on the old code: alert-box.js had no alertSegment / inSegment.
import {describe, expect, it} from 'vitest';
import {alertSegment, inSegment, SEGMENTS, segmentCounts} from '../components/alerts-global/alert-box';

describe('T-3459 alert segments', () => {
  it('an option or future contract and an index are Options; a stock symbol is Stocks; no symbol is other', () => {
    expect(alertSegment({tradingsymbol: 'NIFTY26N1725300CE', symbol: 'NIFTY'})).toBe('options');
    expect(alertSegment({tradingsymbol: 'RELIANCE26NOV2500PE', symbol: 'RELIANCE'})).toBe('options');
    expect(alertSegment({tradingsymbol: 'BANKNIFTY26JANFUT'})).toBe('options');
    expect(alertSegment({symbol: 'SENSEX'})).toBe('options');
    expect(alertSegment({symbol: 'FORCEMOT'})).toBe('stocks');
    expect(alertSegment({symbol: 'PETRONET', category: 'STOCK_IDEA'})).toBe('stocks');
    expect(alertSegment({})).toBe('other');
  });

  it('a segment keeps its rows, data/service rows and every critical row; All keeps everything', () => {
    const rows = [
      {id: 'a', segment: 'stocks', tier: 'act'}, {id: 'b', segment: 'options', tier: 'act'},
      {id: 'c', segment: 'stocks', tier: 'crit'}, {id: 'd', segment: 'other', tier: 'act'}];
    expect(inSegment(rows, 'options').map((r) => r.id)).toEqual(['b', 'c', 'd']);
    expect(inSegment(rows, 'stocks').map((r) => r.id)).toEqual(['a', 'c', 'd']);
    expect(inSegment(rows, 'all')).toHaveLength(4);
    expect(segmentCounts(rows)).toEqual({all: 4, options: 1, stocks: 2});
    expect(SEGMENTS.map(([k]) => k)).toEqual(['all', 'options', 'stocks']);
  });
});
