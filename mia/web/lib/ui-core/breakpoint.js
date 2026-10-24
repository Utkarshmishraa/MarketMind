// T-1397 (T-1394 section 3.6): which layout breakpoint a screen width uses, and the KPI / grid counts there. Pure ES
// module (no DOM, no fetch, no imports; the Desk loads it as /ui-core/breakpoint.js, wired in B3). `layout` is LAYOUT
// from mia/web/lib/ui-layout.js.

export function breakpointFor(width, layout) {
  const bp = layout.bp;
  if (bp.phone && width <= bp.phone.maxWidth) return 'phone';
  const widths = Object.keys(bp).filter(k => /^\d+$/.test(k)).map(Number).sort((a, b) => a - b);
  let key = widths[0];
  for (const w of widths) if (width >= w) key = w;
  return String(key);
}

// KPIs shown at this width (a page defines up to kpiMax in priority order; the phone shows all in a sideways row)
export function kpiCount(width, layout) {
  const key = breakpointFor(width, layout);
  return key === 'phone' ? layout.kpiMax : layout.bp[key].kpis;
}

export function gridCols(width, hasList, layout) {
  const key = breakpointFor(width, layout);
  return key === 'phone' ? layout.bp.phone.cols : layout.bp[key].cols[hasList ? 'list' : 'full'];
}

// T-1643 (851 px: Dashboard titles cut beside "more", Trades cards 70 px wide with one word per line): the breakpoint's
// columns also fit the grid's own width, so a card is never narrower than minCardW (the grid's --card-min-w, ui.css).
// The smallest breakpoint's counts apply from 780 px up and would otherwise squeeze 3 or 2 cards into a narrow screen.
export function fitCols(cols, gridWidth, minCardW, gap) {
  if (!(cols > 0) || !(gridWidth > 0) || !(minCardW > 0)) return cols;
  return Math.max(1, Math.min(cols, Math.floor((gridWidth + gap) / (minCardW + gap))));
}
