// T-1146 (owner 20 Oct): the two charts of a pair share one time window; an echo of a window set by the sync is ignored.
import { describe, expect, it } from 'vitest';
import { createTimeSync } from '../components/chart-v2/time-sync.js';

function fakeChart({ refuse = false } = {}) {
  const subs = new Set();
  const chart = {
    window: null, sets: 0,
    timeScale: () => ({
      subscribeVisibleTimeRangeChange: f => subs.add(f),
      unsubscribeVisibleTimeRangeChange: f => subs.delete(f),
      setVisibleRange: r => { if (refuse) throw new Error('outside the data'); chart.sets += 1; chart.window = r; subs.forEach(f => f(r)); },   // the library echoes
    }),
    user: r => { chart.window = r; subs.forEach(f => f(r)); },   // a scroll or zoom by the trader
    listeners: () => subs.size,
  };
  return chart;
}

describe('T-1146 one time window for a chart pair', () => {
  it('scrolling either chart moves the other to the same times, without bouncing back', () => {
    const sync = createTimeSync();
    const main = fakeChart(), pane = fakeChart();
    sync.add(main); sync.add(pane);
    main.user({ from: 1000, to: 5000 });
    expect(pane.window).toEqual({ from: 1000, to: 5000 });
    expect(pane.sets).toBe(1);
    expect(main.sets).toBe(0);              // the echo from the pane did not reach back to the main chart
    pane.user({ from: 2000, to: 6000 });
    expect(main.window).toEqual({ from: 2000, to: 6000 });
    expect(main.sets).toBe(1);
  });
  it('a chart that refuses the window keeps its own; removing a chart unsubscribes it', () => {
    const sync = createTimeSync();
    const main = fakeChart(), pane = fakeChart({ refuse: true });
    const off = sync.add(main); sync.add(pane);
    expect(() => main.user({ from: 1, to: 2 })).not.toThrow();
    off();
    expect(main.listeners()).toBe(0);
    expect(sync.size()).toBe(1);
  });
  it('a chart that joins later can take the window the pair already shows (load order never decides it)', () => {
    const sync = createTimeSync();
    const main = fakeChart();
    sync.add(main);
    expect(sync.current()).toBeNull();
    main.user({ from: 100, to: 900 });
    expect(sync.current()).toEqual({ from: 100, to: 900 });
  });
});
