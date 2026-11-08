// T-1486 (design review #15, dataviz review 23 Oct section 0 / 8): every chart colour comes from the UI tokens
// (core/config/ui/tokens.json through lib/chart-palette.js), and the chart palette passes a validator run in both
// themes. Fails on the old code: ~25 hex values lived in the chart files, the default indicators failed light contrast
// (VWAP 1.87:1, EMA 20 2.14:1) and the six market-level hues could not be told apart under deuteranopia.
import { readFileSync, readdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';
import { INDICATORS, buildLevelLines } from '../lib/chart-history.js';
import { CHART_INDICATORS } from '../components/chart/catalogue.js';
import { MINE_STYLES } from '../components/chart/trade-marks.js';
import { chartPalette, themeTokens } from '../lib/chart-palette.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const web = path.resolve(here, '..');
const tokens = JSON.parse(readFileSync(path.resolve(web, '../config/ui/tokens.json'), 'utf8')).color;

describe('T-1486 no chart file holds a colour value of its own', () => {
  const chartDir = path.join(web, 'components/chart');
  const files = [...readdirSync(chartDir).filter(f => /\.(js|jsx|css)$/.test(f)).map(f => path.join(chartDir, f)),
    path.join(web, 'lib/chart-history.js'), path.join(web, 'lib/chart-palette.js')];
  // a colour literal: #rgb / #rrggbb / #rrggbbaa, or rgb()/rgba()/hsl() with numbers; plain transparent black (no colour,
  // used for invisible series and shadows) is allowed
  const literal = /#[0-9a-f]{3}(?:[0-9a-f]{3}(?:[0-9a-f]{2})?)?\b|\b(?:rgba?|hsla?)\(\s*(?!0\s*,\s*0\s*,\s*0\s*[,)])\d/gi;
  for (const file of files) {
    it(path.relative(web, file), () => {
      const hits = readFileSync(file, 'utf8').split('\n').flatMap((line, i) => (line.match(literal) || []).map(m => `${i + 1}: ${m}`));
      expect(hits).toEqual([]);
    });
  }
});

describe('T-1486 every chart tone is a token', () => {
  const names = new Set(Object.keys(tokens.dark));
  it('indicators, your trade lines and the market / idea levels name tokens', () => {
    for (const def of CHART_INDICATORS) expect(names.has(def.tone), def.id).toBe(true);
    for (const [key, style] of Object.entries(MINE_STYLES)) expect(names.has(style.tone), key).toBe(true);
  });
  it('market levels are one neutral tone told apart by dash pattern, not six hues', () => {
    const lines = buildLevelLines({ pdh: 110, pdl: 90, pdc: 100, or_high: 105, or_low: 95, high_20d: 120, low_20d: 80, high_52w: 150, low_52w: 50 }, {});
    expect(new Set(lines.map(l => l.color))).toEqual(new Set([themeTokens('dark').lineStrong]));
    const dash = k => lines.find(l => l.title.startsWith(k)).lineStyle;
    expect(new Set([dash('PDH'), dash('ORH'), dash('20D H')]).size).toBe(3);
  });
  it('the plot is the midpoint of bg and panel (in dark the design system plot colour)', () => {
    expect(chartPalette(null).plot).toBe('#12161c');
  });
});

// ── the validator: WCAG contrast on the plot and colour separation for normal vision and simulated colour blindness ──
const rgb = hex => [1, 3, 5].map(i => parseInt(hex.slice(i, i + 2), 16));
const lin = c => { const v = c / 255; return v <= 0.04045 ? v / 12.92 : ((v + 0.055) / 1.055) ** 2.4; };
const lum = hex => { const [r, g, b] = rgb(hex).map(lin); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
const contrast = (a, b) => { const [x, y] = [lum(a), lum(b)].sort((p, q) => q - p); return (x + 0.05) / (y + 0.05); };
const CVD = {   // Machado et al. 2009, severity 1, on linear RGB
  deuteranopia: [[0.367322, 0.860646, -0.227968], [0.280085, 0.672501, 0.047413], [-0.01182, 0.04294, 0.968881]],
  protanopia: [[0.152286, 1.052583, -0.204868], [0.114503, 0.786281, 0.099216], [-0.003882, -0.048116, 1.051998]],
};
function lab([r, g, b]) {
  const c = v => Math.min(Math.max(v, 0), 1);
  [r, g, b] = [c(r), c(g), c(b)];
  const f = t => (t > 216 / 24389 ? Math.cbrt(t) : (24389 / 27 * t + 16) / 116);
  const X = (0.4124 * r + 0.3576 * g + 0.1805 * b) / 0.95047, Y = 0.2126 * r + 0.7152 * g + 0.0722 * b, Z = (0.0193 * r + 0.1192 * g + 0.9505 * b) / 1.08883;
  return [116 * f(Y) - 16, 500 * (f(X) - f(Y)), 200 * (f(Y) - f(Z))];
}
function deltaE(a, b, kind = null) {
  const sim = hex => { const v = rgb(hex).map(lin); return kind ? CVD[kind].map(row => row.reduce((s, m, j) => s + m * v[j], 0)) : v; };
  const [p, q] = [lab(sim(a)), lab(sim(b))];
  return Math.hypot(p[0] - q[0], p[1] - q[1], p[2] - q[2]);
}
const pairs = list => list.flatMap((a, i) => list.slice(i + 1).map(b => [a, b]));

for (const theme of ['dark', 'light']) {
  describe(`T-1486 validator, ${theme} theme`, () => {
    const t = themeTokens(theme);
    const onByDefault = [...new Set(INDICATORS.filter(i => i.on && i.kind === 'overlay').map(i => i.tone))];
    it('every line on the plot is at least 3:1 against it (indicators, levels, candles, your lines)', () => {
      const tones = new Set([...CHART_INDICATORS.map(i => i.tone), ...Object.values(MINE_STYLES).map(s => s.tone), 'up', 'down', 'lineStrong', 'dec', 'crit', 'ok', 'info']);
      for (const tone of tones) expect(contrast(t[tone], t.plot), `${tone} ${t[tone]} on ${t.plot}`).toBeGreaterThanOrEqual(3);
    });
    it('up / down candles stay apart for normal vision and colour blindness', () => {
      for (const kind of [null, 'deuteranopia', 'protanopia']) expect(deltaE(t.up, t.down, kind), String(kind)).toBeGreaterThanOrEqual(20);
    });
    it('the indicators drawn by default stay apart from each other under colour blindness', () => {
      expect([...onByDefault].sort()).toEqual(['act', 'dec']);   // T-1637 (owner 30 Oct): VWAP (act) + EMA 20 (dec) only
      for (const [a, b] of pairs(onByDefault)) {
        for (const kind of [null, 'deuteranopia', 'protanopia']) expect(deltaE(t[a], t[b], kind), `${a}/${b} ${kind}`).toBeGreaterThanOrEqual(15);
      }
    });
  });
}
