import {describe, expect, it} from 'vitest';
import {addManualWatchItem, clearLegacyWatch, manualWatchKey, normalizeManualWatch, readLegacyWatch, removeManualWatchItem} from '../components/chart/manual-watch';

describe('Charts manual watch', () => {
  it('normalizes symbols, rejects unsupported records and keeps the first duplicate', () => {
    expect(normalizeManualWatch([
      {kind: 'stock', symbol: ' reliance ', label: 'Reliance'},
      {kind: 'stock', symbol: 'RELIANCE', label: 'new label'},
      {kind: 'trade', symbol: 'NIFTY'},
      {kind: 'stock', symbol: 'BAD SYMBOL'},
      {kind: 'index', symbol: 'BANKNIFTY'},
    ])).toEqual([
      {kind: 'stock', symbol: 'RELIANCE', label: 'Reliance'},
      {kind: 'index', symbol: 'BANKNIFTY', label: 'BANKNIFTY'},
    ]);
  });

  it('adds newest first, de-duplicates by exchange and keeps the list bounded', () => {
    const base = Array.from({length: 64}, (_, i) => ({kind: 'stock', symbol: `SYM${i}`, label: `Sym ${i}`}));
    const list = addManualWatchItem(base, {kind: 'stock', symbol: 'NIFTY26OCT25200CE', exchange: 'NFO'});
    expect(list).toHaveLength(60);   // T-3758: the server's bound
    expect(list[0]).toEqual({kind: 'stock', symbol: 'NIFTY26OCT25200CE', label: 'NIFTY26OCT25200CE', exchange: 'NFO'});
    expect(addManualWatchItem(list, list[0])).toEqual(list);
    expect(manualWatchKey(list[0])).not.toBe(manualWatchKey({kind: 'stock', symbol: list[0].symbol}));
  });

  it('removes one watched chart; the old browser list is read once and its key deleted (T-3758)', () => {
    const store = new Map();
    const storage = {getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value), removeItem: key => store.delete(key)};
    const items = normalizeManualWatch([{kind: 'index', symbol: 'NIFTY'}, {kind: 'stock', symbol: 'INFY'}]);
    storage.setItem('marketmind.chart.manual-watch.v1', JSON.stringify(items));
    expect(readLegacyWatch(storage)).toEqual(items);
    clearLegacyWatch(storage);
    expect(readLegacyWatch(storage)).toEqual([]);
    expect(store.size).toBe(0);
    expect(removeManualWatchItem(items, manualWatchKey(items[0]))).toEqual([items[1]]);
    expect(readLegacyWatch({getItem: () => '{broken'})).toEqual([]);
    expect(() => clearLegacyWatch({removeItem: () => { throw new Error('blocked'); }})).not.toThrow();
  });
});
