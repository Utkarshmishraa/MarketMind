// T-1397 (T-1394 section 3.6): which layout breakpoint a screen width uses, and the KPI / grid counts there. Pure ES
// module (no DOM, no fetch, no imports; the Desk loads it as /ui-core/breakpoint.js, wired in B3). `layout` is LAYOUT
// from mia/web/lib/ui-layout.js.

// T-2115 live check #25 (a phone held sideways, 800 x 384, kept the desktop layout: 296 px of content beside the rail):
// a landscape screen no taller than bp.phone.landscapeMaxHeight and no wider than landscapeMaxWidth is a phone too (the
// same rule as the CSS phone query); a short desktop window (1366 x 420) keeps the desktop layout.
export function breakpointFor(width, layout, height) {
  const bp = layout.bp;
  if (bp.phone && width <= bp.phone.maxWidth) return 'phone';
  if (bp.phone && bp.phone.landscapeMaxHeight && typeof height === 'number' && height <= bp.phone.landscapeMaxHeight && width > height
    && width <= bp.phone.landscapeMaxWidth) return 'phone';
  const widths = Object.keys(bp).filter(k => /^\d+$/.test(k)).map(Number).sort((a, b) => a - b);
  let key = widths[0];
  for (const w of widths) if (width >= w) key = w;
  return String(key);
}

// T-2163: the one phone media query (portrait up to bp.phone.maxWidth, or a short landscape screen), built from the layout
// so JS matchMedia and the CSS phone blocks use the same rule as breakpointFor (the CSS copies are checked against this
// string by tests/t2163-phone-query.test.js; app/ui-tokens.css is generated with it by scripts/ui_tokens.py).
export function phoneMediaQuery(layout) {
  const p = layout.bp.phone;
  return `(max-width: ${p.maxWidth}px), (max-width: ${p.landscapeMaxWidth}px) and (max-height: ${p.landscapeMaxHeight}px) and (orientation: landscape)`;
}

// KPIs shown at this width (a page defines up to kpiMax in priority order; the phone shows all in a sideways row)
export function kpiCount(width, layout, height) {
  const key = breakpointFor(width, layout, height);
  return key === 'phone' ? layout.kpiMax : layout.bp[key].kpis;
}

export function gridCols(width, hasList, layout, height) {
  const key = breakpointFor(width, layout, height);
  return key === 'phone' ? layout.bp.phone.cols : layout.bp[key].cols[hasList ? 'list' : 'full'];
}

// T-1643 (851 px: Dashboard titles cut beside "more", Trades cards 70 px wide with one word per line): the breakpoint's
// columns also fit the grid's own width, so a card is never narrower than minCardW (the grid's --card-min-w, ui.css).
// The smallest breakpoint's counts apply from 600 px up (T-2178: window size classes) and would otherwise squeeze 3 or 2 cards into a narrow screen.
export function fitCols(cols, gridWidth, minCardW, gap) {
  if (!(cols > 0) || !(gridWidth > 0) || !(minCardW > 0)) return cols;
  return Math.max(1, Math.min(cols, Math.floor((gridWidth + gap) / (minCardW + gap))));
}

// T-2491 (owner 30 Oct: Backtest › Idea families with 2 families left the page half empty; News had its own copy of this
// rule, T-2490): the columns each card takes when a page asks its grid to fill its rows. The cards are packed into rows
// of `cols` in reading order, each taking the columns it asks for (`wants`, 1 when not given, never more than `cols`);
// a row that is not full shares its free columns among its own cards, the first (most urgent) ones first. So one card
// takes the whole width, two share it, and a last short row stretches to the edge; a one-column phone keeps one each.
export function fillRows(wants, cols) {
  const c = Math.max(1, Math.floor(Number(cols)) || 1);
  const ws = (wants || []).map(w => Math.min(c, Math.max(1, Math.floor(Number(w)) || 1)));
  const out = [...ws];
  let start = 0;
  while (start < ws.length) {
    let end = start, used = 0;
    while (end < ws.length && used + ws[end] <= c) used += ws[end++];
    const n = end - start, free = c - used;
    for (let i = 0; i < n; i += 1) out[start + i] += Math.floor(free / n) + (i < free % n ? 1 : 0);
    start = end;
  }
  return out;
}
