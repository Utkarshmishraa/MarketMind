import {describe, expect, it} from 'vitest';
import {addManualWatchItem, manualWatchKey, normalizeManualWatch, readManualWatch, removeManualWatchItem, writeManualWatch} from '../components/chart/manual-watch';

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
    const base = Array.from({length: 14}, (_, i) => ({kind: 'stock', symbol: `SYM${i}`, label: `Sym ${i}`}));
    const list = addManualWatchItem(base, {kind: 'stock', symbol: 'NIFTY26OCT25200CE', exchange: 'NFO'});
    expect(list).toHaveLength(12);
    expect(list[0]).toEqual({kind: 'stock', symbol: 'NIFTY26OCT25200CE', label: 'NIFTY26OCT25200CE', exchange: 'NFO'});
    expect(addManualWatchItem(list, list[0])).toEqual(list);
    expect(manualWatchKey(list[0])).not.toBe(manualWatchKey({kind: 'stock', symbol: list[0].symbol}));
  });

  it('removes one watched chart and safely reads/writes browser storage', () => {
    const store = new Map();
    const storage = {getItem: key => store.get(key) ?? null, setItem: (key, value) => store.set(key, value)};
    const items = normalizeManualWatch([{kind: 'index', symbol: 'NIFTY'}, {kind: 'stock', symbol: 'INFY'}]);
    writeManualWatch(storage, items);
    expect(readManualWatch(storage)).toEqual(items);
    expect(removeManualWatchItem(items, manualWatchKey(items[0]))).toEqual([items[1]]);
    expect(readManualWatch({getItem: () => '{broken'})).toEqual([]);
  });
});
