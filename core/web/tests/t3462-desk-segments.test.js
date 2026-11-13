// T-3462 (owner 13 Nov 2026: "refining our desk where we can have all different option as button to click and select...
// like option buying/selling, stocks buying, stock options"; chose two rows of buttons: instrument and side): every Desk
// row maps to an instrument and a side, and the sections filter by both with counts. Fails on the old code:
// desk-view-model.js had no segment functions.
import {describe, expect, it} from 'vitest';
import {rowInstrument, rowSide, segmentButtonCounts, segmentSections} from '../components/desk/desk-view-model';

const sections = [
  {id: 'act', rows: [
    {key: 'a', group: 'stock_option', label: 'Buy RADICO NOV 4650 CE'},
    {key: 'b', group: 'stock', label: 'Buy PNB'},
    {key: 'c', group: 'index_option', label: 'Buy NIFTY NOV 25300 CE'}]},
  {id: 'watch', rows: [
    {key: 'd', group: 'stock', label: 'Sell TATASTEEL'},
    {key: 'e', group: 'index_level', label: 'NIFTY 25,400'},
    {key: 'f', group: 'pick', label: 'Next up'}]}];

describe('T-3462 Desk segment buttons', () => {
  it('maps each row to its instrument and side', () => {
    expect(['a', 'b', 'c', 'd', 'e', 'f'].map(k => rowInstrument(sections.flatMap(s => s.rows).find(r => r.key === k))))
      .toEqual(['stock_option', 'stock', 'index', 'stock', 'index', null]);
    expect(rowSide({label: 'Sell TATASTEEL'})).toBe('sell');
    expect(rowSide({label: 'NIFTY 25,400'})).toBeNull();
  });

  it('filters by instrument and side together; the bands stay; All keeps rows with no instrument', () => {
    const keys = (inst, side) => segmentSections(sections, inst, side).map(s => s.rows.map(r => r.key));
    expect(keys('all', 'all')).toEqual([['a', 'b', 'c'], ['d', 'e', 'f']]);
    expect(keys('stock', 'all')).toEqual([['b'], ['d']]);
    expect(keys('stock', 'sell')).toEqual([[], ['d']]);
    expect(keys('index', 'sell')).toEqual([[], []]);   // option selling: empty until selling setups exist
  });

  it('each button counts under the other row\'s choice', () => {
    const c = segmentButtonCounts(sections, 'stock', 'all');
    expect(c.inst).toEqual({all: 6, index: 2, stock_option: 1, stock: 2});
    expect(c.side).toEqual({all: 2, buy: 1, sell: 1});
  });
});
