// T-1070 / T-1486: the ONE source of every chart colour (canvas series, price lines, markers, swatches), read from the
// UI token file core/config/ui/tokens.json for the current theme. Charts need real colour strings, so this returns hex /
// rgba, not var(--...). Up = blue, down = orange (never green / red, which mean healthy / critical).
// T-1486 (dataviz review 23 Oct, section 8, validator run in tests/t1486-chart-tokens.test.js): a chart colour is a
// TONE, a token name (`up`, `act`, `lineStrong`, ...), resolved here; no chart file holds a colour value of its own.
// The plot surface is the midpoint of `bg` and `panel` (in dark exactly the design system's plot colour); tokens.json has no
// plot token and is frozen (T-1395), so it is derived rather than added.
import tokens from '../../config/ui/tokens.json';

type Tokens = Record<string, string>;
const hex2 = (n: number): string => Math.round(n).toString(16).padStart(2, '0');
const rgb = (hex: string): number[] => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const mix = (a: string, b: string, w = 0.5): string => `#${rgb(a).map((v, i) => hex2(v * (1 - w) + rgb(b)[i] * w)).join('')}`;
/** A token colour at an opacity, as rgba(). */
export const withAlpha = (hex: string, alpha: number): string => `rgba(${rgb(hex).join(',')},${alpha})`;

export const themeOf = (doc: Document | null = typeof document === 'undefined' ? null : document): 'light' | 'dark' =>
  (doc?.documentElement?.dataset?.theme === 'light' ? 'light' : 'dark');

/** The token colours of one theme ('dark' | 'light'), plus the derived plot surface. */
export function themeTokens(theme: string = themeOf()): Tokens & {plot: string} {
  const t: Tokens = tokens.color[theme === 'light' ? 'light' : 'dark'];
  return { ...t, plot: mix(t.bg, t.panel) };
}

/** One tone (a token name) in the current theme, optionally at an opacity. An unknown tone is `muted`. */
export function chartColor(tone: string, { alpha = 1, theme = themeOf() }: {alpha?: number; theme?: string} = {}): string {
  const t = themeTokens(theme);
  const hex = t[tone] || t.muted;
  return alpha === 1 ? hex : withAlpha(hex, alpha);
}

/** The palette every candle chart uses, for the current theme. */
export type ChartPalette = ReturnType<typeof chartPalette>;
export function chartPalette(doc: Document | null = typeof document === 'undefined' ? null : document) {
  const t = themeTokens(themeOf(doc));
  const light = themeOf(doc) === 'light';
  // T-2517: `font` is the one monospace stack (tokens.json font.mono): a canvas cannot read var(--font-mono)
  // owner 16 Nov 2026 (one type scale): the axis text is the scale's smallest step (tokens.json type.f12)
  return {plot: t.plot, text: t.muted, grid: t.line, up: t.up, down: t.down, font: tokens.font.mono, fontPx: tokens.type.f12,
    upSoft: withAlpha(t.up, light ? 0.30 : 0.35), downSoft: withAlpha(t.down, light ? 0.28 : 0.30),
    cross: withAlpha(t.dec, light ? 0.50 : 0.55), neutral: withAlpha(t.muted, light ? 0.35 : 0.40)};
}

/** Candle series options in the house colours. */
export function candleColors(p: {up: string; down: string} = chartPalette()) {
  return {upColor: p.up, downColor: p.down, borderUpColor: p.up, borderDownColor: p.down, wickUpColor: p.up, wickDownColor: p.down};
}
