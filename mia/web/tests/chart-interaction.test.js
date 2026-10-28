// T-284 / A-13 / FT-16 + T-283 keyboard part: plain wheel scrolls the page; zoom needs Ctrl/Cmd or a click-focus.
import { describe, expect, it } from 'vitest';
import { chartInteractionOptions, wireChartInteraction } from '../lib/chart-interaction';

function fixture() {
  const state = { range: { from: 0, to: 100 }, fits: 0 };
  const chart = { timeScale: () => ({
    getVisibleLogicalRange: () => state.range,
    setVisibleLogicalRange: r => { state.range = r; },
    coordinateToLogical: x => x, fitContent: () => { state.fits += 1; },
  }) };
  const listeners = {}, docListeners = {}, classes = new Set(), attrs = {};
  const chip = { hidden: true, textContent: '', setAttribute() {}, remove() {} };
  const container = {
    style: {}, classList: { add: c => classes.add(c), remove: c => classes.delete(c) },
    setAttribute: (k, v) => { attrs[k] = v; }, appendChild() {}, contains: n => n === container,
    getBoundingClientRect: () => ({ left: 0 }),
    addEventListener: (n, f) => { listeners[n] = f; }, removeEventListener: n => { delete listeners[n]; },
  };
  const doc = { createElement: () => chip, addEventListener: (n, f) => { docListeners[n] = f; }, removeEventListener: n => { delete docListeners[n]; } };
  const store = new Map();
  const storage = { getItem: k => store.get(k) ?? null, setItem: (k, v) => store.set(k, v) };
  const timers = [];
  const unwire = wireChartInteraction(chart, container, { doc, storage, setTimer: (f, ms) => { timers.push([f, ms]); return timers.length; }, clearTimer() {} });
  const wheel = (extra = {}) => { const e = { deltaY: 100, clientX: 50, prevented: false, preventDefault() { this.prevented = true; }, ...extra }; listeners.wheel(e); return e; };
  return { state, listeners, docListeners, classes, attrs, chip, container, unwire, wheel, store, timers };
}

describe('chart interaction policy', () => {
  it('forces wheel scroll/zoom off even when a caller asks for it, keeps pinch and drag', () => {
    const o = chartInteractionOptions({ height: 100, handleScroll: { mouseWheel: true }, handleScale: { mouseWheel: true, pinch: false } });
    expect(o.handleScroll.mouseWheel).toBe(false);
    expect(o.handleScale.mouseWheel).toBe(false);
    expect(o.handleScale.pinch).toBe(true);
    expect(o.handleScroll.pressedMouseMove).toBe(true);
    expect(o.height).toBe(100);
  });

  // T-2118: the chart owns its touch area: one finger dragged sideways pans the chart (the page keeps vertical swipes
  // through the frame's touch-action: pan-y). Fails on the old policy (horzTouchDrag off: the drag scrolled the page).
  it('T-2118 a sideways finger drag pans the chart, a vertical one never does', () => {
    const o = chartInteractionOptions({ handleScroll: { horzTouchDrag: false, vertTouchDrag: true } });
    expect(o.handleScroll.horzTouchDrag).toBe(true);
    expect(o.handleScroll.vertTouchDrag).toBe(false);
  });

  it('plain wheel is not consumed and does not change the range', () => {
    const f = fixture();
    const e = f.wheel();
    expect(e.prevented).toBe(false);
    expect(f.state.range).toEqual({ from: 0, to: 100 });
  });

  it('Ctrl or Cmd + wheel zooms around the pointer and is consumed', () => {
    const f = fixture();
    const e = f.wheel({ ctrlKey: true, deltaY: -100 });
    expect(e.prevented).toBe(true);
    expect(f.state.range.to - f.state.range.from).toBeLessThan(100);
    const g = fixture();
    g.wheel({ metaKey: true, deltaY: 100 });
    expect(g.state.range.to - g.state.range.from).toBeGreaterThan(100);
  });

  it('Shift + wheel pans', () => {
    const f = fixture();
    const e = f.wheel({ shiftKey: true });
    expect(e.prevented).toBe(true);
    expect(f.state.range).toEqual({ from: 10, to: 110 });
  });

  it('click focuses (outline class + chip); while focused plain wheel zooms; Esc releases', () => {
    const f = fixture();
    f.listeners.mousedown();
    expect(f.classes.has('chart-focused')).toBe(true);
    expect(f.chip.textContent).toBe('Chart focused · Esc to release');
    expect(f.wheel().prevented).toBe(true);
    f.docListeners.keydown({ key: 'Escape' });
    expect(f.classes.has('chart-focused')).toBe(false);
    expect(f.wheel().prevented).toBe(false);
  });

  it('focus is never taken automatically and the chart is keyboard reachable', () => {
    const f = fixture();
    expect(f.classes.has('chart-focused')).toBe(false);
    expect(f.attrs.tabindex).toBe('0');
  });

  it('arrows pan, +/- zoom and R resets only while focused; typing in an input never pans', () => {
    const f = fixture();
    const key = (k, target) => { const e = { key: k, target, prevented: false, preventDefault() { this.prevented = true; } }; f.docListeners.keydown(e); return e; };
    expect(key('ArrowRight').prevented).toBe(false);
    f.listeners.mousedown();
    expect(key('ArrowRight', { tagName: 'INPUT' }).prevented).toBe(false);
    expect(key('ArrowRight').prevented).toBe(true);
    expect(f.state.range).toEqual({ from: 10, to: 110 });
    key('ArrowLeft');
    expect(f.state.range).toEqual({ from: 0, to: 100 });
    key('+');
    expect(f.state.range.to - f.state.range.from).toBeLessThan(100);
    key('r');
    expect(f.state.fits).toBe(1);
  });

  it('click outside and leaving for 3 s release the focus', () => {
    const f = fixture();
    f.listeners.mousedown();
    f.docListeners.mousedown({ target: {} });
    expect(f.classes.has('chart-focused')).toBe(false);
    f.listeners.mousedown();
    f.listeners.mouseleave();
    expect(f.timers.at(-1)[1]).toBe(3000);
    f.timers.at(-1)[0]();
    expect(f.classes.has('chart-focused')).toBe(false);
  });

  it('the first-use hint shows at most three times', () => {
    const f = fixture();
    for (let i = 0; i < 5; i += 1) { f.chip.hidden = true; f.chip.textContent = ''; f.wheel(); }
    expect(f.store.get('mia.chart.wheelHintShown')).toBe('3');
  });

  it('cleanup removes every listener', () => {
    const f = fixture();
    f.unwire();
    expect(Object.keys(f.listeners)).toEqual([]);
    expect(Object.keys(f.docListeners)).toEqual([]);
  });
});
