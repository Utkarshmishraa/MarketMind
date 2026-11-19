// T-3949 / T-4030 (17 Nov 2026 click audit at 1280 px: AI, Research and System have six key-figure tiles in a
// five-column strip, so the sixth sat alone on a second row, folded behind "+1"; owner 14:20: one fluid rule for any
// screen, no per-width table). The ONE row rule of the shared KPI strip (lib/ui-core/ui.css .ui-kpis): a row holds as
// many tiles as the strip's width takes at layout.json kpiMinW each (bp.phone.kpiWidth where tile words wrap, up to
// bp.phone.landscapeMaxWidth); tiles that fit draw as one row of exactly that many, more wrap into the fewest rows spread
// evenly, never a lone tile; every tile is shown outside the phone, a phone shows bp.phone.kpiTiles. The test reads the
// stylesheet's own formula and works it out for container widths from 360 to 2560 px (odd ones included). Fails on the
// old code: the strip drew a breakpoint's --kpis columns in one clipped row and folded the rest.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import KpiStrip, {kpisShown} from '../components/ui/KpiStrip';
import {DrawerProvider} from '../components/ui/Drawer';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = readFileSync(path.join(WEB, 'lib/ui-core/ui.css'), 'utf8');
const PHONE = LAYOUT.bp.phone;

/** the strip's @supports block: its formulas exactly as the browser reads them */
const block = (css.match(/@supports \([^{]*atan2[^{]*\{\s*\.ui-kpis \{([^}]*)\}/) || [])[1] || '';
const decl = name => (block.match(new RegExp(`(?:^|[\\s;])${name}:\\s*([^;]+);`)) || [])[1] || '';

/** works out one CSS expression for the given custom property values (calc = brackets; round, min, max, tan, atan2) */
function evaluate(expr, v) {
  let js = expr.replace(/var\(--kpi-n, var\(--kpi-max\)\)/g, String(v.n));
  for (const [name, val] of Object.entries({'kpi-max': LAYOUT.kpiMax, 'kpi-tiles': v.tiles, 'kpi-shown': v.shown, 'kpi-fit': v.fit,
    'kpi-rows': v.rows, gap: LAYOUT.gap, 'kpi-min-w': v.minW})) js = js.replaceAll(`var(--${name})`, String(val));
  js = js.replace(/100cqi/g, String(v.width)).replaceAll('atan2(', 'ATAN2(').replaceAll('tan(', 'TAN(')
    .replaceAll('round(down, ', 'RDOWN(').replaceAll('round(up, ', 'RUP(').replaceAll('calc(', '(')
    .replace(/\bmin\(/g, 'MIN(').replace(/\bmax\(/g, 'MAX(');
  expect(js, expr).toMatch(/^[\d\s()+\-*/.,A-Z2]+$/);
  return Function('MIN', 'MAX', 'TAN', 'ATAN2', 'RDOWN', 'RUP', `return ${js};`)(Math.min, Math.max, Math.tan, Math.atan2,
    (x, s) => Math.floor(x / s) * s, (x, s) => Math.ceil(x / s) * s);
}
/** the rows and columns the strip draws for n tiles in a page `viewport` px wide */
function stripAt(viewport, n) {
  const width = viewport - 2 * LAYOUT.pad;
  const v = {n, width, minW: viewport <= PHONE.landscapeMaxWidth ? PHONE.kpiWidth : LAYOUT.kpiMinW,
    tiles: viewport <= PHONE.maxWidth ? PHONE.kpiTiles : LAYOUT.kpiMax};
  v.shown = evaluate(decl('--kpi-shown'), v);
  v.fit = evaluate(decl('--kpi-fit'), v);
  v.rows = evaluate(decl('--kpi-rows'), v);
  const cols = evaluate(decl('--kpi-cols'), v);
  return {...v, cols};
}
const WIDTHS = [360, 390, 480, 599, 600, 700, 800, 1023, 1024, 1100, 1280, 1366, 1440, 1536, 1600, 1700, 1920, 2240, 2560];

describe('T-3949 / T-4030 the KPI strip: one row, or even rows, from its width', () => {
  it('the strip formula is in the shared stylesheet and reads the layout values, no width table', () => {
    expect(decl('--kpi-fit')).toMatch(/100cqi/);
    expect(decl('height')).toMatch(/var\(--kpi-rows\) \* var\(--kpi-h\)/);
    expect(css).not.toMatch(/var\(--kpis\)/);
    for (const bp of Object.values(LAYOUT.bp)) expect(bp.kpis).toBeUndefined();
    expect(css).toMatch(/\.ui-page \{ container-type: inline-size; \}/);
  });

  it('at 1280 px six tiles draw as 3 + 3; at 1920 as one row of six', () => {
    expect(stripAt(1280, 6)).toMatchObject({rows: 2, cols: 3});
    expect(stripAt(1920, 6)).toMatchObject({rows: 1, cols: 6});
  });

  it('every width from 360 to 2560 px and every tile count: all shown tiles fit, rows even, no tile under the minimum', () => {
    for (const w of WIDTHS) {
      for (let n = 1; n <= LAYOUT.kpiMax; n += 1) {
        const {rows, cols, shown, fit, width, minW} = stripAt(w, n);
        const at = `${w} px, ${n} tiles`;
        expect(shown, at).toBe(Math.min(n, w <= PHONE.maxWidth ? PHONE.kpiTiles : LAYOUT.kpiMax));
        expect(rows * cols, at).toBeGreaterThanOrEqual(shown);
        expect(rows * cols - shown, at).toBeLessThan(rows);                 // spread evenly: each row short by at most one
        expect(cols, at).toBeLessThanOrEqual(fit);
        if (cols > 1) expect((width - (cols - 1) * LAYOUT.gap) / cols, at).toBeGreaterThanOrEqual(minW);
        if (shown <= fit) expect({rows, cols}, at).toEqual({rows: 1, cols: shown});
      }
    }
  });

  it('outside the phone every tile is shown (none folded behind "+N"); a phone keeps bp.phone.kpiTiles', () => {
    expect(kpisShown(false, LAYOUT.kpiMax)).toBe(LAYOUT.kpiMax);
    expect(kpisShown(true, LAYOUT.kpiMax)).toBe(Math.min(PHONE.kpiTiles, LAYOUT.kpiMax));
    const html = renderToStaticMarkup(<DrawerProvider><KpiStrip kpis={Array.from({length: 6}, (_, i) => ({id: `k${i}`, label: `K${i}`, value: '1'}))} /></DrawerProvider>);
    expect(html).toMatch(/style="--kpi-n:6"/);
    expect(html).not.toMatch(/data-kpi-hidden/);
  });

  // T-3949 reopened (live 19 Nov 2026 at 1280 px: News 'Your trades and holdings' drew 125 px of its 131 px in a 245 px
  // tile, five tiles in the row). Root cause: a fresh or closed figure shows no age, but its empty age slot still kept
  // --kpi-age-w (14ch) of the label's line. Fails on the old stylesheet: no rule for the empty slot.
  it('a tile that shows no age gives its whole first line to the label', () => {
    expect(css).toMatch(/\.ui-kpi-age:empty \{ min-width: 0; \}/);
    expect(css.indexOf('.ui-kpi-age:empty')).toBeGreaterThan(css.indexOf('.ui-kpi-age { '));   // after the slot's own rule, so it wins
    const html = renderToStaticMarkup(<DrawerProvider><KpiStrip kpis={[{id: 'yours', label: 'Your trades and holdings', value: '6', unit: 'stocks'}]} /></DrawerProvider>);
    expect(html).toMatch(/<span class="ui-kpi-label">Your trades and holdings<\/span><span class="ui-kpi-age"><\/span>/);
  });

  // Owner 19 Nov 2026 ('five tiles wrapping 3 + 2 at 1100 px'): the second row of 3 + 2 left a third slot empty. Fails on the
  // old stylesheet (a grid of --kpi-cols equal columns): tiles now wrap as flex items that grow, so a short row fills.
  // The test lays the tiles out the way flex-wrap does (basis = one of --kpi-cols a row, growth shares what is left).
  const rowWidths = (viewport, n) => {
    const {cols, width} = stripAt(viewport, n);
    const gap = LAYOUT.gap;
    const basis = (width - (cols - 1) * gap) / cols - 0.5;
    const rows = [];
    for (let left = n; left > 0; left -= cols) rows.push(Math.min(cols, left));
    return rows.map((k) => ({k, each: (width - (k - 1) * gap) / k, basis}));
  };
  it('five tiles fill every row at any width: 5 across when they fit, else 3 + 2 with the two stretched', () => {
    expect(css).toMatch(/\.ui-kpis \{[^}]*display: flex; flex-wrap: wrap;/);
    expect(css).toMatch(/\.ui-kpis > \.ui-kpi \{ flex: 1 1 calc\(/);
    expect(stripAt(1100, 5)).toMatchObject({rows: 2, cols: 3});
    expect(rowWidths(1100, 5).map((r) => r.k)).toEqual([3, 2]);
    expect(rowWidths(1100, 5)[1].each).toBeGreaterThan(rowWidths(1100, 5)[0].each);   // the second row's two share the whole row
    expect(stripAt(1366, 5)).toMatchObject({rows: 1, cols: 5});
    for (let w = 700; w <= 2560; w += 37) {
      const {rows, cols} = stripAt(w, 5);
      const sizes = rowWidths(w, 5).map((r) => r.k);
      expect(sizes.reduce((a, b) => a + b, 0), `${w} px`).toBe(5);
      expect(sizes.length, `${w} px`).toBe(rows);
      if (rows === 2) expect(sizes, `${w} px`).toEqual([3, 2]);
      expect(Math.min(...sizes), `${w} px`).toBeGreaterThanOrEqual(1);
      expect(cols, `${w} px`).toBeGreaterThanOrEqual(1);
    }
  });

  it('the page grid gives the strip its own height (no fixed one-row track)', () => {
    expect(css).toMatch(/\.ui-page \{[^}]*grid-template-rows: auto minmax\(0, 1fr\)/);
  });
});
