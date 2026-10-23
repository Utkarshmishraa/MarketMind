// T-1146 (owner 20 Oct): the two charts of a pair share one time window. The main chart leads; the other chart moves the
// pair only while the trader scrolls or zooms it; the echo of a window the sync set is ignored.
import { describe, expect, it } from 'vitest';
import { createTimeSync } from '../components/chart/time-sync.js';

function fakeChart({ refuse = false, shift = 0 } = {}) {
  const subs = new Set(), handlers = {};
  const chart = {
    window: null, sets: 0,
    element: { addEventListener: (t, f) => { handlers[t] = f; }, removeEventListener: t => { delete handlers[t]; } },
    timeScale: () => ({
      subscribeVisibleLogicalRangeChange: f => subs.add(f),
      unsubscribeVisibleLogicalRangeChange: f => subs.delete(f),
      // the library echoes the window back, sometimes adjusted by a bar (shift)
      setVisibleLogicalRange: r => { if (refuse) throw new Error('outside the data'); chart.sets += 1; chart.window = r; subs.forEach(f => f({ from: r.from + shift, to: r.to + shift })); },
    }),
    fit: r => { chart.window = r; subs.forEach(f => f(r)); },                      // a programmatic fit on load
    user: r => { handlers.wheel?.(); chart.window = r; subs.forEach(f => f(r)); },   // the trader scrolls / zooms
    listeners: () => subs.size + Object.keys(handlers).length,
  };
  return chart;
}

describe('T-1146 one time window for a chart pair', () => {
  it('the main chart leads: its fit and its scroll move the other chart; an adjusted echo does not bounce back', () => {
    let t = 1000;
    const sync = createTimeSync({ now: () => t });
    const main = fakeChart(), pane = fakeChart({ shift: 60 });
    sync.add(main, { leader: true, element: main.element }); sync.add(pane, { element: pane.element });
    main.fit({ from: 1000, to: 5000 });
    expect(pane.window).toEqual({ from: 1000, to: 5000 });
    expect(main.sets).toBe(0);                      // the pane's adjusted echo did not reach back
    t += 1000;
    main.user({ from: 2000, to: 6000 });
    expect(pane.window).toEqual({ from: 2000, to: 6000 });
    expect(sync.current()).toEqual({ from: 2000, to: 6000 });
  });
  it("the other chart's own fit never moves the pair (load order cannot decide it); the trader's scroll on it does", () => {
    let t = 1000;
    const sync = createTimeSync({ now: () => t });
    const main = fakeChart(), pane = fakeChart();
    sync.add(main, { leader: true, element: main.element }); sync.add(pane, { element: pane.element });
    pane.fit({ from: 0, to: 9000 });
    expect(main.window).toBeNull();
    t += 5000;
    pane.user({ from: 3000, to: 4000 });
    expect(main.window).toEqual({ from: 3000, to: 4000 });
  });
  it('a chart that refuses the window keeps its own; removing a chart removes its listeners', () => {
    const sync = createTimeSync();
    const main = fakeChart(), pane = fakeChart({ refuse: true });
    const off = sync.add(main, { leader: true, element: main.element }); sync.add(pane, { element: pane.element });
    expect(() => main.user({ from: 1, to: 2 })).not.toThrow();
    off();
    expect(main.listeners()).toBe(0);
    expect(sync.size()).toBe(1);
  });
});
