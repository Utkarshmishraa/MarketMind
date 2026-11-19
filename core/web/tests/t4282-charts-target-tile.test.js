// T-4282 (live review 20 Nov 2026): the Charts tile read 'To Target 1: 2.80 reached -₹182' while the price was already 2.80 past Target 1
// (a loss sign on a gain), and the card said '0 fills' for an open trade. A reached target is money gained beyond it; the tile moves
// on to the next target; no read fills are 'not read', never 0. Fails on the old code. SIMULATED trade, fixed values.
import {describe, expect, it} from 'vitest';
import {chartKpis} from '../components/chart/chart-kpis';
import {tradeLines} from '../components/chart/trade-marks';

const t0 = Math.floor(Date.parse('2026-11-19T09:15:00+05:30') / 1000);
const closed = [0, 1].map(i => ({time: t0 + i * 300, open: 220, high: 226, low: 219, close: 224, volume: 10}));
const trade = (targets) => ({status: 'OPEN', side: 'BUY', quantity: 65, levels: {status: 'AVAILABLE', current_stop: 190, targets},
  level_sources: {in_force: {stop: 190, source: 'MIA_RULE'}, mia: {stop: 190}}});
const tile = (last, targets) => chartKpis({d: {closed, lastPrice: last, age: {tone: 'LIVE', secs: 3}}, view: {option: true, trade: trade(targets)}, staleSeconds: 60})
  .find(k => k.id === 't1');

describe('T-4282 the target tile', () => {
  it('with Target 1 reached it names Target 2 and the rupees to go', () => {
    expect(tile(224.65, [221.85, 238.4])).toMatchObject({label: 'To Target 2', value: '13.75', unit: 'to go'});
    expect(tile(224.65, [221.85, 238.4]).detail).toContain('Target 1 reached');
    expect(tile(224.65, [221.85, 238.4]).change).toMatch(/^\+/);
  });
  it('with every target reached it says how far beyond, in gained rupees, never a minus', () => {
    const k = tile(224.65, [221.85]);
    expect(k).toMatchObject({label: 'To Target 1', value: '2.80', unit: 'beyond it', state: 'ok'});
    expect(k.change).toMatch(/^\+₹182/);
    expect(k.change).not.toMatch(/[−-]/);
  });
  it('a target still ahead is unchanged: to go, with the rupees there', () => {
    expect(tile(220, [221.85])).toMatchObject({label: 'To Target 1', value: '1.85', unit: 'to go'});
  });
  it('an open trade with no read fills says so, not 0 fills', () => {
    const open = {status: 'OPEN', side: 'BUY', quantity: 65, avg_price: 188.95, level_sources: {}};
    expect(tradeLines(open, [], {journalOk: true}).lines[0].title).toBe('YOUR OPEN AVG 188.95 (fills not read)');
  });
});
