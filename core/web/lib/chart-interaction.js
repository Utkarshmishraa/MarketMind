// @ts-nocheck T-4123: JSDoc backlog of tsconfig.checkjs.json; delete this line once the file checks clean
// T-284 / A-13 / FT-16: one wheel and keyboard policy for every chart in the MIA client, matching the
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
export const CHART_SCROLL = { mouseWheel: false, pressedMouseMove: true, horzTouchDrag: true, vertTouchDrag: false };
export const CHART_SCALE = { mouseWheel: false, pinch: true, axisPressedMouseMove: true };
export const WHEEL_HINT_KEY = 'mia.chart.wheelHintShown';
export const WHEEL_HINT_MAX = 3;
export const ZOOM_FACTOR = 1.18;
export const PAN_FRACTION = 0.1;
export const RELEASE_DELAY_MS = 3000;

// Merge the policy over any caller options so no chart can switch the wheel back on.
export function chartInteractionOptions(options = {}) {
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
export function visibleTimeRange(chart) {
  try { return chart?.timeScale?.().getVisibleRange?.() ?? null; } catch { return null; }
}
/** The visible bar-index range {from, to} of a chart, or null (no chart, no window yet, removed). Never throws. */
export function visibleLogicalRange(chart) {
  try {
    const r = chart?.timeScale?.().getVisibleLogicalRange?.() ?? null;
    return r && Number.isFinite(r.from) && Number.isFinite(r.to) ? r : null;
  } catch { return null; }
}
/** Sets a chart's bar-index window; false (nothing thrown) when the range or the chart cannot take it. */
export function setLogicalRange(chart, range) {
  if (!range || !Number.isFinite(range.from) || !Number.isFinite(range.to) || range.from > range.to) return false;
  try { chart.timeScale().setVisibleLogicalRange(range); return true; } catch { return false; }
}

function zoomRange(chart, factor, anchorX, container) {
  const scale = chart.timeScale();
  const range = visibleLogicalRange(chart);
  if (!range) return;
  let at = (range.from + range.to) / 2;
  if (Number.isFinite(anchorX)) {
    const left = container.getBoundingClientRect ? container.getBoundingClientRect().left : 0;
    const logical = scale.coordinateToLogical(anchorX - left);
    if (logical != null) at = logical;
  }
  setLogicalRange(chart, { from: at - (at - range.from) * factor, to: at + (range.to - at) * factor });
}

/** The zoom buttons: 'in' | 'out', keeping the window's right edge, so the current candle stays where it is. */
export function zoomChart(chart, direction) {
  const range = visibleLogicalRange(chart);
  if (!range) return false;
  const factor = direction === 'in' ? 1 / ZOOM_FACTOR : ZOOM_FACTOR;
  return setLogicalRange(chart, { from: range.to - (range.to - range.from) * factor, to: range.to });
}

/**
 * The window of the default view as bar indexes: from the selected range's first bar to the newest bar plus the right
 * offset. Older pages read by scrolling back stay loaded and left of it. Null when it cannot be told. Pure.
 */
export function defaultWindow(times, rangeStart, rightOffset = 0) {
  if (!Array.isArray(times) || !times.length || !Number.isFinite(rangeStart)) return null;
  const from = times.findIndex(t => Number(t) >= rangeStart);
  return from < 0 ? null : { from, to: times.length - 1 + rightOffset };
}

function panRange(chart, direction) {
  const range = visibleLogicalRange(chart);
  if (!range) return;
  const step = (range.to - range.from) * PAN_FRACTION * direction;
  setLogicalRange(chart, { from: range.from + step, to: range.to + step });
}

// T-398 (additive): keyboard crosshair stepping. Returns the new candle index for an arrow / Home / End key, or null
// when the key is not a stepping key. Clamped to [0, length - 1]; the first press lands on the newest candle.
export function stepCrosshairIndex(current, key, length) {
  if (!length) return null;
  const last = length - 1;
  const at = Number.isInteger(current) ? current : null;
  if (key === 'ArrowLeft') return at === null ? last : Math.max(0, at - 1);
  if (key === 'ArrowRight') return at === null ? last : Math.min(last, at + 1);
  if (key === 'Home') return 0;
  if (key === 'End') return last;
  return null;
}

// T-398 (additive): two-finger horizontal pan on touch (one finger: CHART_SCROLL.horzTouchDrag, T-2118); a long press
// shows the crosshair (the library's default touch tracking).
export function wireTouchPan(chart, container) {
  if (!chart || !container?.addEventListener) return () => {};
  let lastX = null;
  const mid = e => (e.touches[0].clientX + e.touches[1].clientX) / 2;
  const onStart = e => { lastX = e.touches?.length === 2 ? mid(e) : null; };
  const onMove = e => {
    if (e.touches?.length !== 2 || lastX === null) return;
    const x = mid(e);
    const range = visibleLogicalRange(chart);
    const width = container.clientWidth || 1;
    if (range) {
      const bars = ((x - lastX) / width) * (range.to - range.from);
      setLogicalRange(chart, { from: range.from - bars, to: range.to - bars });
    }
    lastX = x;
  };
  const onEnd = e => { if ((e.touches?.length || 0) < 2) lastX = null; };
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
export function wireChartInteraction(chart, container, { doc = globalThis.document, storage, setTimer = setTimeout, clearTimer = clearTimeout, reset = () => chart.timeScale().fitContent() } = {}) {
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

  let focused = false, hintTimer = null, leaveTimer = null;
  const say = (text, ms) => {
    chip.textContent = text; chip.hidden = false; clearTimer(hintTimer);
    if (ms) hintTimer = setTimer(() => { chip.hidden = !focused; if (focused) chip.textContent = 'Chart focused · Esc to release'; }, ms);
  };
  const focus = () => { focused = true; container.classList?.add('chart-focused'); say('Chart focused · Esc to release', 0); };
  const release = () => { focused = false; container.classList?.remove('chart-focused'); chip.hidden = true; clearTimer(leaveTimer); };

  const onWheel = event => {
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
  const onKey = event => {
    if (event.key === 'Escape') { if (focused) release(); return; }
    if (!focused) return;
    const tag = String(event.target?.tagName || '').toUpperCase();
    if (tag === 'INPUT' || tag === 'TEXTAREA' || tag === 'SELECT') return;   // typing elsewhere never pans the chart
    const map = { ArrowLeft: () => panRange(chart, -1), ArrowRight: () => panRange(chart, 1),
      '+': () => zoomRange(chart, 1 / ZOOM_FACTOR), '=': () => zoomRange(chart, 1 / ZOOM_FACTOR),
      '-': () => zoomRange(chart, ZOOM_FACTOR), r: reset, R: reset };
    const act = map[event.key];
    if (act) { event.preventDefault(); act(); }
  };
  const onDown = () => { if (!focused) focus(); };
  const onLeave = () => { clearTimer(leaveTimer); if (focused) leaveTimer = setTimer(release, RELEASE_DELAY_MS); };
  const onEnter = () => clearTimer(leaveTimer);
  const onDocDown = event => { if (focused && !container.contains(event.target)) release(); };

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
