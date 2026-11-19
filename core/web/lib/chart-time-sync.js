// T-1146 (owner 20 Oct: "scrolling or changing time frame on one is not reflecting on both charts"): the charts of a pair
// (underlying + option, or premium + underlying) share ONE visible time window. The main chart leads: its window (its fit
// on load, or the trader's scroll / zoom) is applied to the other chart. The other chart moves the pair only while the
// trader scrolls or zooms it; its own fit on load never does, so what the pair shows never depends on which chart's
// candles arrived first (gate 20 Oct: two stable captures, 11 243 px apart). A chart that was just given a window ignores
// the change event that comes back (the library may adjust the window by a bar, so it is not compared by value).
// T-1510 root cause 2 (owner 23 Oct 22:10): the window was copied as a TIME range. lightweight-charts places bars by their
// index, so a sparse option (fewer bars) or a chart with its right offset clamped away drew the same time window at another
// bar spacing (measured 29.8 vs 16.4 px; 18.9 vs 16.6 px): the candles of one time were not under each other. Both charts
// now carry the same bar times (pairing.withWhitespace), so the window is copied as a LOGICAL (bar index) range, and both
// price axes are kept equally wide.
// T-1510: the pair also shares ONE crosshair. Hovering a candle on one chart puts the other chart's crosshair on the bar
// of the same time (both panes carry the same bar times, pairing.withWhitespace), at that chart's own price there. Only a
// pointer move of the trader is copied (a crosshair this sync set is never copied back), and leaving the chart clears both.
// `data-hover-time` on each chart element names the time under the shared crosshair (for the tests and the readout).
// lightweight-charts spaces bars by the plot width, so both charts of a pair keep the same price-axis width and right
// offset (dataviz review 23 Oct, section 8: "the same rightPriceScale.minimumWidth on both")
import { setLogicalRange, visibleLogicalRange, visibleTimeRange } from './chart-interaction';
export const PRICE_AXIS_PX = 72;
export const RIGHT_OFFSET = 4;
const QUIET_MS = 250, ACTIVE_MS = 2000;   // a scroll or zoom counts as the trader's for 2 s
const INPUT = ['pointerdown', 'wheel', 'touchstart', 'keydown'];

/** The close of the last real (non-whitespace) bar at or before `time` in a series' data, or null. Pure. */
export function valueAt(points, time) {
  const list = Array.isArray(points) ? points : [];
  let lo = 0, hi = list.length - 1, hit = -1;
  while (lo <= hi) { const mid = (lo + hi) >> 1; if (Number(list[mid].time) <= Number(time)) { hit = mid; lo = mid + 1; } else hi = mid - 1; }
  for (let i = hit; i >= 0; i -= 1) {
    const v = list[i].close ?? list[i].value;
    if (Number.isFinite(Number(v)) && v !== null) return Number(v);
  }
  return null;
}

export function createTimeSync({ now = () => Date.now() } = {}) {
  const charts = new Map();   // chart -> {leader, quietUntil, activeUntil}
  let shared = null;          // the window the pair shows now
  let syncing = false;        // true while this sync moves another chart's crosshair
  let clearing = false;       // true while this sync clears the pair's crosshairs
  // T-1510: both price axes take the widest one's width (a NIFTY axis is wider than a premium axis), so the plots are
  // equally wide and one bar index is one x on both
  const axisWidth = () => {
    const widths = [...charts.keys()].map(c => { try { return Number(c.priceScale?.('right')?.width?.()) || 0; } catch { return 0; } });
    const want = Math.max(PRICE_AXIS_PX, ...widths);
    for (const [c, s] of charts) {
      if (s.axis === want) continue;
      s.axis = want;
      try { c.applyOptions?.({ rightPriceScale: { minimumWidth: want } }); } catch { /* old API */ }
    }
  };
  // T-3570: the stamps read the window through the never-throwing readers (a pane with no bar yet threw 'Value is null'
  // inside the library's range event and took the tab down); a chart this sync no longer holds (removed) is never read
  const record = (chart, st) => {
    if (!charts.has(chart)) return;
    const range = /** @type {{from: unknown, to: unknown} | null} */ (visibleTimeRange(chart));
    if (st.element?.dataset && range) {
      st.element.dataset.visibleFrom = String(range.from);
      st.element.dataset.visibleTo = String(range.to);
      st.element.dataset.barSpacing = String(chart.timeScale().options?.().barSpacing ?? '');
      // T-1510: the bar-index window (a time range reports only the real bars, so a sparse option's ends differ)
      const logical = visibleLogicalRange(chart);
      if (logical) { st.element.dataset.logicalFrom = Number(logical.from).toFixed(2); st.element.dataset.logicalTo = Number(logical.to).toFixed(2); }
    }
  };
  const apply = (chart, st, range) => {
    st.quietUntil = now() + QUIET_MS;
    if (setLogicalRange(chart, range)) {
      st.pending = false;
      if (st.element?.dataset) { st.element.dataset.timeSync = 'ready'; st.element.removeAttribute?.('title'); }
      record(chart, st);
    } else {
      st.quietUntil = 0;
      st.pending = true;
      if (st.element?.dataset) {
        st.element.dataset.timeSync = 'pending';
        st.element.title = 'Waiting for matching chart history';
      }
    }
  };
  return {
    reset() { shared = null; for (const st of charts.values()) { st.quietUntil = 0; st.activeUntil = 0; } },
    // a follower whose history could not take the pair's window yet takes it once its candles arrive; a chart that already
    // shows it is never moved again by a repaint (owner 12 Nov: a new candle re-imposed the saved window, so the view
    // jumped and never followed the right edge; the library's own shiftVisibleRangeOnNewBar keeps a scrolled view still)
    reapply(chart) { const st = charts.get(chart); if (st && shared && !st.leader && st.pending) apply(chart, st, shared); },
    /** @param {any} chart @param {{leader?: boolean, element?: HTMLElement | null, series?: any}} [opts] */
    add(chart, { leader = false, element = null, series = null } = {}) {
      const st = { leader, element, series, quietUntil: 0, activeUntil: 0, synced: null, pending: false };
      const ts = chart.timeScale();
      const mark = () => { st.activeUntil = now() + ACTIVE_MS; };
      INPUT.forEach(type => element?.addEventListener(type, mark, { passive: true }));
      const onChange = range => {
        if (charts.size > 1) axisWidth();
        if (range) record(chart, st);                         // the data-visible-* stamps follow what the chart shows
        if (!range || now() < st.quietUntil) return;          // the echo of a window this sync just set
        if (!st.leader && now() > st.activeUntil) return;     // a follower's own fit never moves the pair
        shared = range;
        for (const [other, os] of charts) {
          if (other === chart) continue;
          apply(other, os, range);
        }
      };
      ts.subscribeVisibleLogicalRangeChange(onChange);
      const stamp = (s, time) => {
        if (!s.element?.dataset) return;
        if (time === null || time === undefined) delete s.element.dataset.hoverTime;
        else s.element.dataset.hoverTime = String(time);
      };
      const onCross = param => {
        const time = param?.time;
        // a crosshair this sync set (lightweight-charts reports it like a pointer move, without a sourceEvent)
        if (syncing) { if (time !== undefined && time !== null) stamp(st, time); return; }   // a crosshair this sync is setting (on a whitespace bar the library reports no time)
        if (time !== undefined && time !== null && time === st.synced) { stamp(st, time); return; }
        if (time === undefined || time === null) {
          // a follower being cleared by this sync, or a chart nobody hovers: only its own stamp goes
          if (clearing) { st.synced = null; stamp(st, null); return; }
          // a follower this sync placed: the library may report it again later without a time (a whitespace bar); it
          // stays until the chart the trader hovers is left
          if (st.synced !== null) return;
          // the pointer left the chart the trader was hovering: every chart of the pair clears
          clearing = true;
          try {
            stamp(st, null);
            for (const [other, os] of charts) {
              if (other === chart) continue;
              os.synced = null;
              try { other.clearCrosshairPosition(); } catch { /* old API */ }
              stamp(os, null);
            }
          } finally { clearing = false; }
          return;
        }
        st.synced = null;   // this chart is the one the trader hovers now
        stamp(st, time);
        for (const [other, os] of charts) {
          if (other === chart || !os.series) continue;
          let points = null;
          try { points = os.series.data(); } catch { points = null; }
          const value = valueAt(points, time);
          if (value === null) continue;
          os.synced = time;
          syncing = true;
          try { other.setCrosshairPosition(value, time, os.series); stamp(os, time); } catch { os.synced = null; /* time outside that chart */ }
          finally { syncing = false; }
        }
      };
      chart.subscribeCrosshairMove?.(onCross);
      charts.set(chart, st);
      return () => {
        charts.delete(chart);
        ts.unsubscribeVisibleLogicalRangeChange(onChange);
        chart.unsubscribeCrosshairMove?.(onCross);
        INPUT.forEach(type => element?.removeEventListener(type, mark));
      };
    },
    // a chart that joins (or reloads) takes the window the pair already shows instead of fitting its own candles
    current: () => shared,
    size: () => charts.size,
  };
}
