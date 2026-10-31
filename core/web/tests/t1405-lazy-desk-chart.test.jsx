// T-1405 (d): the Desk's chart drawer loads the chart library (PairedChart -> lightweight-charts) only when a chart is
// opened, never with the Desk itself. Fails on the old static import: importing DeskChart evaluated PairedChart.
import {describe, expect, it, vi} from 'vitest';

const state = vi.hoisted(() => ({loaded: 0}));
vi.mock('@/components/chart/PairedChart', () => {
  state.loaded += 1;
  return {default: () => null};
});

describe('T-1405 lazy Desk chart', () => {
  it('importing the Desk chart module does not load the chart library', async () => {
    const mod = await import('@/components/desk/DeskChart');
    expect(typeof mod.DeskChartBody).toBe('function');
    expect(state.loaded).toBe(0);
  });
});
