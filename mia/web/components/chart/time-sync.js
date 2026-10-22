// T-1146 (owner 20 Oct: "scrolling or changing time frame on one is not reflecting on both charts"): the charts of a pair
// (underlying + option, or premium + underlying) share ONE visible time window. The main chart leads: its window (its fit
// on load, or the trader's scroll / zoom) is applied to the other chart. The other chart moves the pair only while the
// trader scrolls or zooms it; its own fit on load never does, so what the pair shows never depends on which chart's
// candles arrived first (gate 20 Oct: two stable captures, 11 243 px apart). A chart that was just given a window ignores
// the change event that comes back (the library may adjust the window by a bar, so it is not compared by value).
const QUIET_MS = 250, ACTIVE_MS = 2000;   // a scroll or zoom counts as the trader's for 2 s
const INPUT = ['pointerdown', 'wheel', 'touchstart', 'keydown'];

export function createTimeSync({ now = () => Date.now() } = {}) {
  const charts = new Map();   // chart -> {leader, quietUntil, activeUntil}
  let shared = null;          // the window the pair shows now
  const record = (chart, st) => {
    const range = chart.timeScale().getVisibleRange?.();
    if (st.element?.dataset && range) {
      st.element.dataset.visibleFrom = String(range.from);
      st.element.dataset.visibleTo = String(range.to);
      st.element.dataset.barSpacing = String(chart.timeScale().options?.().barSpacing ?? '');
    }
  };
  const apply = (chart, st, range) => {
    st.quietUntil = now() + QUIET_MS;
    try {
      chart.timeScale().setVisibleRange(range);
      if (st.element?.dataset) { st.element.dataset.timeSync = 'ready'; st.element.removeAttribute?.('title'); }
      record(chart, st);
    } catch {
      st.quietUntil = 0;
      if (st.element?.dataset) {
        st.element.dataset.timeSync = 'pending';
        st.element.title = 'Waiting for matching chart history';
      }
    }
  };
  return {
    reset() { shared = null; for (const st of charts.values()) { st.quietUntil = 0; st.activeUntil = 0; } },
    reapply(chart) { const st = charts.get(chart); if (st && shared && !st.leader) apply(chart, st, shared); },
    add(chart, { leader = false, element = null } = {}) {
      const st = { leader, element, quietUntil: 0, activeUntil: 0 };
      const ts = chart.timeScale();
      const mark = () => { st.activeUntil = now() + ACTIVE_MS; };
      INPUT.forEach(type => element?.addEventListener(type, mark, { passive: true }));
      const onChange = range => {
        if (range) record(chart, st);                         // the data-visible-* stamps follow what the chart shows
        if (!range || now() < st.quietUntil) return;          // the echo of a window this sync just set
        if (!st.leader && now() > st.activeUntil) return;     // a follower's own fit never moves the pair
        shared = range;
        for (const [other, os] of charts) {
          if (other === chart) continue;
          apply(other, os, range);
        }
      };
      ts.subscribeVisibleTimeRangeChange(onChange);
      charts.set(chart, st);
      return () => {
        charts.delete(chart);
        ts.unsubscribeVisibleTimeRangeChange(onChange);
        INPUT.forEach(type => element?.removeEventListener(type, mark));
      };
    },
    // a chart that joins (or reloads) takes the window the pair already shows instead of fitting its own candles
    current: () => shared,
    size: () => charts.size,
  };
}
