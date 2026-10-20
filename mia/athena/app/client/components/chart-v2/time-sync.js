// T-1146 (owner 20 Oct: "scrolling or changing time frame on one is not reflecting on both charts"): the charts of a pair
// (underlying + option, or premium + underlying) share ONE visible time window. Scrolling or zooming either chart moves the
// other to the same IST times. A window set here comes back as a change event from the chart it was set on; that echo is
// recognised and ignored, so the two charts never bounce a window back and forth.
const same = (a, b) => Boolean(a && b) && Number(a.from) === Number(b.from) && Number(a.to) === Number(b.to);

export function createTimeSync() {
  const charts = new Map();   // chart -> the window this sync last set on it
  let shared = null;          // the window the pair shows now (last one any chart reported)
  return {
    add(chart) {
      const ts = chart.timeScale();
      const onChange = range => {
        if (!range) return;
        if (same(charts.get(chart), range)) { charts.set(chart, null); return; }   // our own echo
        shared = range;
        for (const other of charts.keys()) {
          if (other === chart) continue;
          charts.set(other, range);
          // a window outside the other chart's candles is refused by the library; that chart keeps its own window
          try { other.timeScale().setVisibleRange(range); } catch { charts.set(other, null); }
        }
      };
      ts.subscribeVisibleTimeRangeChange(onChange);
      charts.set(chart, null);
      return () => { charts.delete(chart); ts.unsubscribeVisibleTimeRangeChange(onChange); };
    },
    // T-1146: a chart that joins (or reloads) takes the window the pair already shows instead of fitting its own candles,
    // so the result never depends on which chart's candles arrived first
    current: () => shared,
    size: () => charts.size,
  };
}
