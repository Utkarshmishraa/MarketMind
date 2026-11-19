// T-3989 (live 17 Nov 2026, TITAN NOV 4950 CE): Charts option volume is units; contracts only from the served lot.
import {describe, expect, it} from 'vitest';
import {chartKpis, volumeDetail} from '../components/chart/chart-kpis.js';

describe('T-3989: Charts option volume is units, contracts only from the served lot', () => {
  const closed = [0, 1].map(i => ({time: 1763350200 + i * 900, open: 100, high: 101, low: 99, close: 100, volume: i ? 200375 : 200375}));
  it('a TITAN option with lot 175 and volume 4,00,750 says units and 2,290 contracts (old code: "contracts")', () => {
    const v = chartKpis({d: {closed, lastPrice: 100, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade: {status: 'CLOSED', lot_size: 175}}, staleSeconds: 60}).find(k => k.id === 'volume');
    expect(v.unit).toBe('units');
    expect(v.detail).toContain('2,290 contracts of 175');
  });
  it('T-4019: a future (or a contract opened by its code) says units too, never shares', () => {
    const volume = view => chartKpis({d: {closed, lastPrice: 100, age: {tone: 'LIVE', secs: 3}}, view, staleSeconds: 60}).find(k => k.id === 'volume');
    expect(volume({option: false, basis: 'contract', trade: {status: 'CLOSED', kind: 'FUTURE', lot_size: 30}}).unit).toBe('units');   // old: shares
    expect(volume({option: false, basis: 'contract', trade: null}).detail).toContain('units (contracts × lot size)');
    expect(volume({option: false, basis: 'spot', trade: null}).unit).toBe('shares');   // a stock stays shares
  });
  it('without a served lot no contract count is made up', () => {
    expect(volumeDetail(400750, true, null)).not.toMatch(/contracts of/);
    expect(volumeDetail(400750, false, null)).not.toMatch(/units/);
  });
});
