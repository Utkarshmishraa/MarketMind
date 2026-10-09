// T-521 Live chart readability (user 9 Oct 2026: "too crowded with all the marking ... text appears twice").
// The "Show:" toggles on the toolbar decide which drawn groups reach the canvas. They are display preferences only
// (remembered per browser); turning a group off removes its series data / price lines without refetching anything.

export const SHOW_KEY = 'mia.chart.v2.show';
export const SHOW_GROUPS = [
  { id: 'levels', label: 'Levels', title: 'Level lines: previous day, opening range, swing and 20-day / 52-week highs and lows, idea levels' },
  { id: 'mine', label: 'My trades', title: 'My trade: fill markers, open average, first entry, stop and target lines' },
  { id: 'indicators', label: 'Indicators', title: 'Indicator overlays and panes (EMA, VWAP, Supertrend, Bollinger, volume average, RSI, ATR, ADX)' },
  { id: 'labels', label: 'Labels', title: 'Text on the price lines and fill markers (the price box on the axis stays)' },
];
export const SHOW_DEFAULT = Object.freeze({ levels: true, mine: true, indicators: true, labels: true });

/** Reads the remembered choice; anything missing or unreadable falls back to the default (all on). */
export function loadShow(storage) {
  try {
    const raw = JSON.parse((storage ?? window.localStorage).getItem(SHOW_KEY) || '{}');
    const out = { ...SHOW_DEFAULT };
    for (const k of Object.keys(SHOW_DEFAULT)) if (typeof raw?.[k] === 'boolean') out[k] = raw[k];
    return out;
  } catch { return { ...SHOW_DEFAULT }; }
}
export function saveShow(show, storage) {
  try { (storage ?? window.localStorage).setItem(SHOW_KEY, JSON.stringify(show)); } catch { /* preference only */ }
}

/** The lines that reach the canvas: my-trade lines follow "My trades", every other line follows "Levels". */
export function drawnLines(lines, show = SHOW_DEFAULT) {
  return (lines || []).filter(l => (l.group === 'mine' ? show.mine : show.levels));
}
/** Fill markers follow "My trades"; "Labels" off keeps the arrow and drops its text. */
export function drawnMarkers(markers, show = SHOW_DEFAULT) {
  if (!show.mine) return [];
  return show.labels ? (markers || []) : (markers || []).map(m => ({ ...m, text: '' }));
}
/** "Indicators" off switches every indicator off for painting, without touching the per-indicator choices. */
export function effectiveIndicators(indOn, show = SHOW_DEFAULT) {
  return show.indicators ? indOn : Object.fromEntries(Object.keys(indOn || {}).map(k => [k, false]));
}
export function priceLineOptions(l, show = SHOW_DEFAULT) {
  return { price: l.price, color: l.color, lineWidth: l.lineWidth, lineStyle: l.lineStyle, axisLabelVisible: true, title: show.labels ? l.title : '' };
}

/**
 * Replaces the price lines on `series`: removes every line created last time, then creates one per drawn line. Returns
 * the new handles, which the caller keeps for the next call, so lines never accumulate across polls or re-renders.
 */
export function paintPriceLines(series, previous, lines, show = SHOW_DEFAULT) {
  (previous || []).forEach(h => { try { series.removePriceLine(h); } catch { /* already gone */ } });
  return drawnLines(lines, show).map(l => series.createPriceLine(priceLineOptions(l, show)));
}
