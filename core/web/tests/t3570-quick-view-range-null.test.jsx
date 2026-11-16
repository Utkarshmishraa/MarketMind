// T-3570 (live 16 Nov 14:30, NIFTY 25200 CE and PE): opening the Option chain quick view took the whole tab down with
// "Value is null at getVisibleRange". lightweight-charts 5 throws (not returns null) from getVisibleRange() while its time
// scale has a window but no bar yet, and every range call throws on a removed chart. The pair's time sync read it inside
// the library's range event. Fakes stand in for the library (its 'Value is null' throw); no pixels, no browser.
import {act} from 'react';
import {afterAll, beforeAll, describe, expect, it, vi} from 'vitest';
import {installMiniDom} from './support/mini-dom.js';

const sent = vi.hoisted(() => ({events: []}));
vi.mock('../lib/telemetry', () => ({recordEvent: (event, data) => sent.events.push({event, data}), flush: () => {}}));

import {createTimeSync} from '../components/chart/time-sync.js';
import {setLogicalRange, visibleLogicalRange, visibleTimeRange, zoomChart} from '../lib/chart-interaction.js';
import {QuickViewBoundary} from '../components/chart/quick-view-context.jsx';

const valueIsNull = () => { throw new Error('Value is null'); };

/** A chart whose time scale has a window but no bar yet (the library's state before a pane's first candles). */
function emptyChart({removed = false} = {}) {
  const subs = new Set(), handlers = {};
  const chart = {
    removed, sets: [],
    element: {dataset: {}, addEventListener: (t, f) => { handlers[t] = f; }, removeEventListener: t => { delete handlers[t]; }, removeAttribute: () => {}},
    timeScale: () => {
      if (chart.removed) valueIsNull();
      return {
        subscribeVisibleLogicalRangeChange: f => subs.add(f),
        unsubscribeVisibleLogicalRangeChange: f => subs.delete(f),
        getVisibleRange: valueIsNull,                      // firstIndex is null: ensureNotNull throws
        getVisibleLogicalRange: () => ({from: -0.5, to: 30}),
        setVisibleLogicalRange: r => { chart.sets.push(r); subs.forEach(f => f(r)); },
        options: () => ({barSpacing: 6}),
      };
    },
    fire: r => subs.forEach(f => f(r)),                    // the library's range event (a fit, a resize, setData)
    user: r => { handlers.wheel?.(); subs.forEach(f => f(r)); },
  };
  return chart;
}

describe('T-3570 range reads never throw', () => {
  it('reading the window of a chart with no bar yet, a removed chart or no chart gives null', () => {
    expect(visibleTimeRange(emptyChart())).toBeNull();
    expect(visibleTimeRange(emptyChart({removed: true}))).toBeNull();
    expect(visibleTimeRange(null)).toBeNull();
    expect(visibleLogicalRange(emptyChart({removed: true}))).toBeNull();
    expect(visibleLogicalRange({timeScale: () => ({getVisibleLogicalRange: () => null})})).toBeNull();
    expect(visibleLogicalRange(emptyChart())).toEqual({from: -0.5, to: 30});
  });

  it('setting a window refuses a null range and a removed chart instead of throwing', () => {
    const chart = emptyChart();
    expect(setLogicalRange(chart, null)).toBe(false);
    expect(setLogicalRange(chart, {from: 5, to: 1})).toBe(false);
    expect(chart.sets).toEqual([]);
    expect(setLogicalRange(emptyChart({removed: true}), {from: 0, to: 10})).toBe(false);
    expect(zoomChart(emptyChart({removed: true}), 'in')).toBe(false);
  });

  it("the pair's range event on a pane with no bar yet does not throw, and the follower still takes the window", () => {
    const sync = createTimeSync();
    const under = emptyChart(), option = emptyChart();
    sync.add(under, {leader: true, element: under.element});
    sync.add(option, {element: option.element});
    expect(() => under.fire({from: 0, to: 40})).not.toThrow();   // the old record() threw 'Value is null' here
    expect(option.sets).toEqual([{from: 0, to: 40}]);
    expect(option.element.dataset.timeSync).toBe('ready');
    expect(under.element.dataset.visibleFrom).toBeUndefined();   // nothing to stamp until a bar exists
  });

  it('a removed follower is marked pending, not thrown on', () => {
    let t = 1000;
    const sync = createTimeSync({now: () => t});
    const under = emptyChart(), option = emptyChart();
    sync.add(under, {leader: true, element: under.element});
    sync.add(option, {element: option.element});
    option.removed = true;
    expect(() => under.user({from: 0, to: 40})).not.toThrow();
    expect(option.element.dataset.timeSync).toBe('pending');
  });
});

describe('T-3570 the quick view has its own error boundary', () => {
  let createRoot, quiet;
  beforeAll(async () => {
    installMiniDom();
    globalThis.IS_REACT_ACT_ENVIRONMENT = true;
    window.location = {pathname: '/option-chain'};
    ({createRoot} = await import('react-dom/client'));
    quiet = vi.spyOn(console, 'error').mockImplementation(() => {});   // React reports the caught throw
  });
  afterAll(() => { quiet.mockRestore(); delete globalThis.IS_REACT_ACT_ENVIRONMENT; });

  it('a chart failure inside it shows a card in the drawer and is recorded; the page around it keeps drawing', () => {
    const Throws = () => { throw new Error('Value is null'); };
    const host = document.createElement('div');
    act(() => createRoot(host).render(<div><p>page</p><QuickViewBoundary><Throws /></QuickViewBoundary></div>));
    expect(host.textContent).toContain('page');
    expect(host.textContent).toContain('This quick view stopped working');
    expect(host.textContent).toContain('Try again');
    expect(host.textContent).not.toContain('Value is null');   // plain words on screen, the raw error in the record
    expect(sent.events.map(e => e.data.where)).toEqual(['quick-view']);
  });
});
