// T-3949 (17 Nov 2026 click audit at 1280 px: AI, Research and System have six key-figure tiles in a five-column strip,
// so the sixth sat alone on a second row, folded behind "+1"). The ONE row rule of the shared KPI strip (lib/ui-core/ui.css
// .ui-kpis, from --kpi-n = the page's tiles and --kpis = layout.json bp.*.kpis): tiles that fit one row draw as one row
// of exactly that many; more wrap into the fewest rows, spread evenly (6 where 5 fit: 3 + 3), never a lone tile, and
// every tile is shown outside the phone. The test reads the stylesheet's own formula and works it out for every
// breakpoint of layout.json. Fails on the old code: the strip drew --kpis columns, clipped to one row, the rest folded.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {LAYOUT} from '../lib/ui-layout.js';
import {breakpointFor} from '../lib/ui-core/breakpoint.js';
import KpiStrip, {kpisShown} from '../components/ui/KpiStrip';
import {DrawerProvider} from '../components/ui/Drawer';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const css = readFileSync(path.join(WEB, 'lib/ui-core/ui.css'), 'utf8');

/** the strip's @supports block: the rows and columns formulas exactly as the browser reads them */
const block = (() => {
  const m = css.match(/@supports \(width: round\(up, 1px, 1px\)\) \{\s*\.ui-kpis \{([^}]*)\}/);
  return m ? m[1] : '';
})();
const decl = name => (block.match(new RegExp(`${name.replace(/[()]/g, '\\$&')}:\\s*([^;]+);`)) || [])[1] || '';
/** works out one CSS expression of the strip for n tiles and k a row (round(up, x, 1) = ceil, calc = brackets) */
function evaluate(expr, n, k, rows) {
  const js = expr.replace(/var\(--kpi-n, var\(--kpis\)\)/g, String(n)).replace(/var\(--kpis\)/g, String(k))
    .replace(/var\(--kpi-rows\)/g, String(rows)).replace(/round\(up, /g, 'ceilTo(').replace(/calc\(/g, '(');
  expect(js, expr).toMatch(/^[\d\s()+\-*/.,ceilTo]+$/);
  return Function('ceilTo', `return ${js};`)((x, step) => Math.ceil(x / step) * step);
}
function layoutOf(n, k) {
  const rows = evaluate(decl('--kpi-rows'), n, k, 0);
  const cols = evaluate((decl('grid-template-columns').match(/^repeat\((.*), minmax/) || [])[1] || 'NaN', n, k, rows);
  return {rows, cols};
}

describe('T-3949 the KPI strip: one row, or even rows, never a lone tile', () => {
  it('the strip formula is in the shared stylesheet', () => {
    expect(decl('--kpi-rows')).not.toBe('');
    expect(decl('height')).toMatch(/var\(--kpi-rows\) \* var\(--kpi-h\)/);
  });

  it('at 1280 px six tiles draw as 3 + 3', () => {
    const k = LAYOUT.bp[breakpointFor(1280, LAYOUT, 800)].kpis;
    expect(k).toBeLessThan(6);
    expect(layoutOf(6, k)).toEqual({rows: 2, cols: 3});
  });

  it('every breakpoint and tile count: all tiles fit, no row wider than the breakpoint, the last row not short by 2+', () => {
    for (const [key, bp] of Object.entries(LAYOUT.bp)) {
      if (key === 'phone') continue;
      for (let n = 1; n <= LAYOUT.kpiMax; n += 1) {
        const {rows, cols} = layoutOf(n, bp.kpis);
        const at = `${key}: ${n} tiles`;
        expect(cols, at).toBeLessThanOrEqual(bp.kpis);
        expect(rows * cols, at).toBeGreaterThanOrEqual(n);
        expect(rows * cols - n, at).toBeLessThan(rows);   // spread evenly: each row short by at most one
        if (n <= bp.kpis) expect({rows, cols}, at).toEqual({rows: 1, cols: n});
      }
    }
  });

  it('outside the phone every tile is shown (none folded behind "+N"); a phone keeps bp.phone.kpiTiles', () => {
    expect(kpisShown(false, LAYOUT.kpiMax)).toBe(LAYOUT.kpiMax);
    expect(kpisShown(true, LAYOUT.kpiMax)).toBe(Math.min(LAYOUT.bp.phone.kpiTiles, LAYOUT.kpiMax));
    const html = renderToStaticMarkup(<DrawerProvider><KpiStrip kpis={Array.from({length: 6}, (_, i) => ({id: `k${i}`, label: `K${i}`, value: '1'}))} /></DrawerProvider>);
    expect(html).toMatch(/style="--kpi-n:6"/);
    expect(html).not.toMatch(/data-kpi-hidden/);
  });

  it('the page grid gives the strip its own height (no fixed one-row track)', () => {
    expect(css).toMatch(/\.ui-page \{[^}]*grid-template-rows: auto minmax\(0, 1fr\)/);
  });
});
