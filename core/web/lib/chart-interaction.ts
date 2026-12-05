// T-284 / A-13 / FT-16: one wheel and keyboard policy for every chart in the core client, matching the
// Orchestrator dashboard's MIA_CHART (docs/reviews/2026-10/04-ui-ux.md section 5).
//   - plain wheel is never consumed: the page scrolls;
//   - Ctrl / Cmd + wheel zooms time around the pointer, Shift + wheel pans time;
//   - a click focuses the chart (outline + chip "Chart focused · Esc to release"); while focused, plain wheel
//     zooms, arrows pan, + / - zoom, R resets, Esc releases. Focus is never taken automatically.
// Display only: nothing here touches data, orders or storage (the hint counter is a per-browser convenience).

// T-2118 (owner 28 Oct: "changing timeframe and scrolling the chart breaks the page"): the chart owns its touch area. One
// finger dragged sideways pans the chart (horzTouchDrag); a vertical swipe still scrolls the page, because the chart box
// is `touch-action: pan-y` with `overscroll-behavior: contain` (LiveChart.module.css .frame), so no gesture on the chart
// drags the page sideways or chains into the document.
import { istDateKey } from './ist-format';

// The few chart-library calls used here, written out (the library is imported in one place only: lib/chart-library.js).
export type LogicalRange = {from: number; to: number};
type TimeScale = {getVisibleRange?: () => unknown; getVisibleLogicalRange?: () => LogicalRange | null;
  setVisibleLogicalRange: (range: LogicalRange) => void; coordinateToLogical: (x: number) => number | null; fitContent: () => void};
export type ChartLike = {timeScale: () => TimeScale};
type Box = HTMLElement;

export const CHART_SCROLL = { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false };
export const CHART_SCALE = { mouseWheel: false, pinch: true, axisPressedMouseMove: true };
export const WHEEL_HINT_KEY = 'mia.chart.wheelHintShown';
export const WHEEL_HINT_MAX = 3;
export const ZOOM_FACTOR = 1.18;
export const PAN_FRACTION = 0.1;
export const RELEASE_DELAY_MS = 3000;

// Merge the policy over any caller options so no chart can switch the wheel back on.
export function chartInteractionOptions<O extends {handleScroll?: object; handleScale?: object}>(options: O = {} as O) {
  return {
    ...options,
    handleScroll: { ...(options.handleScroll || {}), ...CHART_SCROLL },
    handleScale: { ...(options.handleScale || {}), ...CHART_SCALE },
  };
}

// T-3570 (live 16 Nov 14:30: opening a NIFTY option quick view took the whole tab down, "Value is null at
// getVisibleRange"): lightweight-charts 5 answers getVisibleRange() with a throw, not null, while its time scale has a
// visible window but no bar yet (a pane before its first candles, or right after its data was emptied), and every range
// call throws on a removed chart. Every range read goes through these: null when the chart has no window to tell.
/** The visible time range {from, to} of a chart, or null (no chart, no bars yet, removed). Never throws. */
export function visibleTimeRange(chart: ChartLike | null | undefined): unknown {
  try { return chart?.timeScale?.().getVisibleRange?.() ?? null; } catch { return null; }
}
/** The visible bar-index range {from, to} of a chart, or null (no chart, no window yet, removed). Never throws. */
export function visibleLogicalRange(chart: ChartLike | null | undefined): LogicalRange | null {
  try {
    const r = chart?.timeScale?.().getVisibleLogicalRange?.() ?? null;
    return r && Number.isFinite(r.from) && Number.isFinite(r.to) ? r : null;
  } catch { return null; }
}
/** Sets a chart's bar-index window; false (nothing thrown) when the range or the chart cannot take it. */
export function setLogicalRange(chart: ChartLike, range: LogicalRange | null | undefined): boolean {
  if (!range || !Number.isFinite(range.from) || !Number.isFinite(range.to) || range.from > range.to) return false;
  try { chart.timeScale().setVisibleLogicalRange(range); return true; } catch { return false; }
}

function zoomRange(chart: ChartLike, factor: number, anchorX?: number, container?: Box): void {
  const scale = chart.timeScale();
  const range = visibleLogicalRange(chart);
  if (!range) return;
  let at = (range.from + range.to) / 2;
  if (Number.isFinite(anchorX)) {
    const box = container as Box;
    const left = box.getBoundingClientRect ? box.getBoundingClientRect().left : 0;
    const logical = scale.coordinateToLogical((anchorX as number) - left);
    if (logical != null) at = logical;
  }
  setLogicalRange(chart, { from: at - (at - range.from) * factor, to: at + (range.to - at) * factor });
}

/** The zoom buttons: 'in' | 'out', keeping the window's right edge, so the current candle stays where it is. */
export function zoomChart(chart: ChartLike, direction: 'in' | 'out' | string): boolean {
  const range = visibleLogicalRange(chart);
  if (!range) return false;
  const factor = direction === 'in' ? 1 / ZOOM_FACTOR : ZOOM_FACTOR;
  return setLogicalRange(chart, { from: range.to - (range.to - range.from) * factor, to: range.to });
}

/**
 * The window of the default view as bar indexes: from the selected range's first bar to the newest bar plus the right
 * offset. Older pages read by scrolling back stay loaded and left of it. Null when it cannot be told. Pure.
 */
export function defaultWindow(times: readonly unknown[] | null | undefined, rangeStart: number, rightOffset: number = 0): LogicalRange | null {
  if (!Array.isArray(times) || !times.length || !Number.isFinite(rangeStart)) return null;
  const from = times.findIndex(t => Number(t) >= rangeStart);
  return from < 0 ? null : { from, to: times.length - 1 + rightOffset };
}

/**
 * T-4257 (owner 20 Nov 2026: "charts load far behind, not the current value, way back data on initial load"): whether the
 * range's own first bar is among the drawn bars (a bar at or after `rangeStart`). It is not while the range's first candle
 * is still forming (Range 1D in the first minutes of a session: the forming bar is not drawn, only the sessions before it
 * are): `defaultWindow` then has no window, and the chart used to fit every loaded candle, six sessions ending yesterday,
 * and never opened on today when its first candle closed. Without a finite `rangeStart` nothing is owed (true). Pure.
 */
export function rangeStartDrawn(times: readonly unknown[] | null | undefined, rangeStart: unknown): boolean {
  if (!Number.isFinite(rangeStart)) return true;
  return Array.isArray(times) && times.some(t => Number(t) >= (rangeStart as number));
}

/**
 * T-4257: the window of the newest drawn session (its first bar to the newest bar plus the right offset), for a range whose
 * own first bar is not drawn yet: what is current, never every loaded candle. Null when the bars are not intraday (one bar a
 * day has no session to open on) or none are drawn. Pure.
 */
function newestSessionWindow(times: readonly unknown[] | null | undefined, rightOffset: number = 0): LogicalRange | null {
  if (!Array.isArray(times) || !times.length) return null;
  const day = (t: unknown) => istDateKey(Number(t) * 1000);
  const last = day(times[times.length - 1]);
  const from = times.findIndex(t => day(t) === last);
  return from < 0 || from === times.length - 1 ? null : { from, to: times.length - 1 + rightOffset };
}

/** T-4257: the window a chart opens on: the range's own (`defaultWindow`), else, while its first bar is not drawn yet, the newest drawn session. */
export function openingWindow(times: readonly unknown[] | null | undefined, rangeStart: unknown, rightOffset: number = 0): LogicalRange | null {
  return defaultWindow(times, rangeStart as number, rightOffset) ?? (Number.isFinite(rangeStart) && !rangeStartDrawn(times, rangeStart) ? newestSessionWindow(times, rightOffset) : null);
}

/**
 * T-3886: whether a repaint put bars between or before the bars drawn last (`drawn`: their count and last time), as a
 * pair's shared bar times do when they arrive: every bar index moves, so a window set before it shows other candles.
 * Newer bars at the right edge (a candle closing) are not it. Pure.
 */
export function barsInserted(drawn: {count: number; last: unknown} | null | undefined, times: readonly unknown[]): boolean {
  if (!drawn || drawn.count <= 0 || times.length <= drawn.count) return false;
  return Number(times[drawn.count - 1]) !== Number(drawn.last);
}

function panRange(chart: ChartLike, direction: number): void {
  const range = visibleLogicalRange(chart);
  if (!range) return;
  const step = (range.to - range.from) * PAN_FRACTION * direction;
  setLogicalRange(chart, { from: range.from + step, to: range.to + step });
}

// T-398 (additive): keyboard crosshair stepping. Returns the new candle index for an arrow / Home / End key, or null
// when the key is not a stepping key. Clamped to [0, length - 1]; the first press lands on the newest candle.
export function stepCrosshairIndex(current: unknown, key: string, length: number): number | null {
  if (!length) return null;
  const last = length - 1;
  const at = Number.isInteger(current) ? (current as number) : null;
  if (key === 'ArrowLeft') return at === null ? last : Math.max(0, at - 1);
  if (key === 'ArrowRight') return at === null ? last : Math.min(last, at + 1);
  if (key === 'Home') return 0;
  if (key === 'End') return last;
  return null;
}

// T-398 (additive): two-finger horizontal pan on touch (one finger: CHART_SCROLL.horzTouchDrag, T-2118); a long press
// shows the crosshair (the library's default touch tracking).
export function wireTouchPan(chart: ChartLike | null | undefined, container: Box | null | undefined): () => void {
  if (!chart || !container?.addEventListener) return () => {};
  let lastX: number | null = null;
  const mid = (e: TouchEvent): number => (e.touches[0].clientX + e.touches[1].clientX) / 2;
  const onStart = (e: TouchEvent) => { lastX = e.touches?.length === 2 ? mid(e) : null; };
  const onMove = (e: TouchEvent) => {
    if (e.touches?.length !== 2 || lastX === null) return;
    const x = mid(e);
    const range = visibleLogicalRange(chart);
    const width = container.clientWidth || 1;
    if (range) {
      const bars = ((x - (lastX as number)) / width) * (range.to - range.from);
      setLogicalRange(chart, { from: range.from - bars, to: range.to - bars });
    }
    lastX = x;
  };
  const onEnd = (e: TouchEvent) => { if ((e.touches?.length || 0) < 2) lastX = null; };
  container.addEventListener('touchstart', onStart, { passive: true });
  container.addEventListener('touchmove', onMove, { passive: true });
  container.addEventListener('touchend', onEnd, { passive: true });
  return () => {
    container.removeEventListener('touchstart', onStart);
    container.removeEventListener('touchmove', onMove);
    container.removeEventListener('touchend', onEnd);
  };
}

// Returns a cleanup function. `doc` and `storage` are injectable for tests.
type Timer = ReturnType<typeof setTimeout>;
export function wireChartInteraction(chart: ChartLike, container: Box, { doc = globalThis.document, storage, setTimer = setTimeout, clearTimer = clearTimeout as (timer: Timer | null) => void, reset = () => chart.timeScale().fitContent() }: {
  doc?: Document; storage?: Pick<Storage, 'getItem' | 'setItem'> | null; setTimer?: (fn: () => void, ms: number) => Timer;
  clearTimer?: (timer: Timer | null) => void; reset?: () => void} = {}): () => void {
  if (!chart || !container || !container.addEventListener || !doc) return () => {};
  const store = storage ?? (() => { try { return globalThis.localStorage; } catch { return null; } })();
  const hintCount = () => { try { return Number(store?.getItem(WHEEL_HINT_KEY)) || 0; } catch { return 0; } };
  const bumpHint = () => { try { store?.setItem(WHEEL_HINT_KEY, String(hintCount() + 1)); } catch { /* convenience only */ } };

  if (container.style && !container.style.position) container.style.position = 'relative';
  container.classList?.add('mia-chart');
  if (container.setAttribute) container.setAttribute('tabindex', '0');   // reachable by keyboard; never focused automatically
  const chip = doc.createElement('div');
  chip.className = 'mia-chart-chip';
  chip.setAttribute?.('role', 'status');
  chip.hidden = true;
  container.appendChild?.(chip);

  let focused = false, hintTimer: Timer | null = null, leaveTimer: Timer | null = null;
  const say = (text: string, ms: number) => {
    chip.textContent = text; chip.hidden = false; clearTimer(hintTimer);
    if (ms) hintTimer = setTimer(() => { chip.hidden = !focused; if (focused) chip.textContent = 'Chart focused · Esc to release'; }, ms);
  };
  const focus = () => { focused = true; container.classList?.add('chart-focused'); say('Chart focused · Esc to release', 0); };
  const release = () => { focused = false; container.classList?.remove('chart-focused'); chip.hidden = true; clearTimer(leaveTimer); };

  const onWheel = (event: WheelEvent) => {
    if (event.ctrlKey || event.metaKey || focused) {
      event.preventDefault();
      zoomRange(chart, event.deltaY > 0 ? ZOOM_FACTOR : 1 / ZOOM_FACTOR, event.clientX, container);
      return;
    }
    if (event.shiftKey) {
      event.preventDefault();
      panRange(chart, (event.deltaY || event.deltaX) > 0 ? 1 : -1);
      return;
    }
    if (hintCount() < WHEEL_HINT_MAX && chip.hidden) { bumpHint(); say('Ctrl + scroll to zoom · or click the chart first', 2000); }
    // plain wheel: neither prevented nor consumed, so the page scrolls
  };
  const onKey = (event: KeyboardEvent) => {
    if (event.key === 'Escape') { if (focused) release(); return; }
    if (!focused) return;
    const tag = String((event.target as Element | null)?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;   // typing elsewhere never pans the chart
    const map: Record<string, () => void> = { ArrowLeft: () => panRange(chart, -1), ArrowRight: () => panRange(chart, 1),
      '+': () => zoomRange(chart, 1 / ZOOM_FACTOR), '=': () => zoomRange(chart, 1 / ZOOM_FACTOR),
      '-': () => zoomRange(chart, ZOOM_FACTOR), r: reset, R: reset };
    const act = map[event.key];
    if (act) { event.preventDefault(); act(); }
  };
  const onDown = () => { if (!focused) focus(); };
  const onLeave = () => { clearTimer(leaveTimer); if (focused) leaveTimer = setTimer(release, RELEASE_DELAY_MS); };
  const onEnter = () => clearTimer(leaveTimer);
  const onDocDown = (event: MouseEvent) => { if (focused && !container.contains(event.target as Node)) release(); };

  container.addEventListener('wheel', onWheel, { passive: false });
  container.addEventListener('mousedown', onDown);
  container.addEventListener('mouseleave', onLeave);
  container.addEventListener('mouseenter', onEnter);
  doc.addEventListener('keydown', onKey);
  doc.addEventListener('mousedown', onDocDown);
  return () => {
    clearTimer(hintTimer); clearTimer(leaveTimer);
    container.removeEventListener('wheel', onWheel);
    container.removeEventListener('mousedown', onDown);
    container.removeEventListener('mouseleave', onLeave);
    container.removeEventListener('mouseenter', onEnter);
    doc.removeEventListener('keydown', onKey);
    doc.removeEventListener('mousedown', onDocDown);
    chip.remove?.();
  };
}
