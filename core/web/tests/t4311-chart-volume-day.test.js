// T-4311 item 2 (live review 20 Nov 2026, a Friday before the open): the volume tile said 'Volume today' for Thursday's candles.
// A closed chart names the session's day; a live one still says today. Fixed candles, no fetch.
import {describe, expect, it} from 'vitest';
import {chartKpis} from '../components/chart/chart-kpis';

const t0 = Math.floor(Date.parse('2026-11-19T09:15:00+05:30') / 1000);
const closed = [0, 1, 2].map(i => ({time: t0 + i * 300, open: 100 + i, high: 103 + i, low: 99 + i, close: 101 + i, volume: 10}));
const volume = age => chartKpis({d: {closed, lastPrice: 103, age}, view: {option: false, trade: null}, staleSeconds: 60}).find(k => k.id === 'volume');

describe('Charts volume tile', () => {
  it('names the session day once the market is closed', () => {
    expect(volume({tone: 'CLOSED', secs: 70000}).label).toBe('Volume Thu 19 Nov');
  });
  it('still says today while live', () => {
    expect(volume({tone: 'LIVE', secs: 3}).label).toBe('Volume today');
  });
});

describe('Charts high-low tile', () => {
  it('says its range is the shown session, not the whole chart range (live 20 Nov: 5D showed the 1D range unlabelled)', () => {
    const tile = chartKpis({d: {closed, lastPrice: 103, age: {tone: 'LIVE', secs: 3}}, view: {option: false, trade: null}, staleSeconds: 60}).find(k => k.id === 'range');
    expect(tile.unit).toBe('shown session');
    expect(tile.value).toBe('6.00');   // the fixture's low 99 to high 105
  });
});
