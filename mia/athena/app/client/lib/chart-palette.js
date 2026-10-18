// T-1070 (owner 19 Oct: one colour code on every page, from the Desk and Dashboard): the chart colours every candle
// chart uses, read for the current theme. Same values as components/chart-v2/ChartV2.jsx and the Dashboard tokens:
// up = blue, down = orange (never green / red, which mean healthy / critical). Charts need real colour strings, so
// this returns hex / rgba, not var(--...).

const DARK = {plot: '#12161c', text: '#a9b2bf', grid: '#2b3340', up: '#79b8ff', down: '#f0883e',
  upSoft: 'rgba(121,184,255,0.35)', downSoft: 'rgba(240,136,62,0.30)', cross: 'rgba(201,179,255,0.55)', neutral: 'rgba(169,178,191,0.40)'};
const LIGHT = {plot: '#fbfcfd', text: '#4a5462', grid: '#d5dae1', up: '#1f5f99', down: '#944308',
  upSoft: 'rgba(31,95,153,0.30)', downSoft: 'rgba(148,67,8,0.28)', cross: 'rgba(91,52,163,0.50)', neutral: 'rgba(74,84,98,0.35)'};

export function chartPalette(doc = typeof document === 'undefined' ? null : document) {
  return doc?.documentElement?.dataset?.theme === 'light' ? LIGHT : DARK;
}

/** Candle series options in the house colours. */
export function candleColors(p = chartPalette()) {
  return {upColor: p.up, downColor: p.down, borderUpColor: p.up, borderDownColor: p.down, wickUpColor: p.up, wickDownColor: p.down};
}
