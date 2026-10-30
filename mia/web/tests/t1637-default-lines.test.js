// T-1637 (owner 30 Oct 07:05): a chart opens with VWAP and EMA 20 only; every other line and pane is off until the trader
// turns it on, and a saved choice still wins. Fails on the old code: EMA 9, EMA 50 and Volume were on by default.
// Pure: the toolbar model on an in-memory storage; no DOM, no clock.
import {describe, expect, it} from 'vitest';
import {chartToggleDefaults, flipToggle, readChartToggles, writeChartToggles} from '../components/chart/toolbar-model';
import {INDICATORS} from '../lib/chart-history';

const memory = () => {
  const map = new Map();
  return {getItem: k => (map.has(k) ? map.get(k) : null), setItem: (k, v) => map.set(k, String(v)), removeItem: k => map.delete(k)};
};
const onIds = indOn => Object.entries(indOn).filter(([, on]) => on).map(([id]) => id).sort();

describe('T-1637 the default chart lines', () => {
  it('no saved choice: VWAP and EMA 20 on, every other line and pane off', () => {
    expect(onIds(chartToggleDefaults().indOn)).toEqual(['ema20', 'vwap']);
    expect(onIds(readChartToggles(memory()).indOn)).toEqual(['ema20', 'vwap']);
    expect(onIds(readChartToggles(null).indOn)).toEqual(['ema20', 'vwap']);   // storage blocked: the defaults
  });

  it('one default for every chart: the shared catalogue says the same', () => {
    expect(INDICATORS.filter(i => i.on).map(i => i.id).sort()).toEqual(['ema20', 'vwap']);
  });

  it("a saved choice still wins: the trader's EMA 9 on and VWAP off come back", () => {
    const storage = memory();
    let state = readChartToggles(storage);
    state = flipToggle(flipToggle(state, 'ind', 'ema9'), 'ind', 'vwap');
    writeChartToggles(storage, state);
    expect(onIds(readChartToggles(storage).indOn)).toEqual(['ema20', 'ema9']);
  });
});
