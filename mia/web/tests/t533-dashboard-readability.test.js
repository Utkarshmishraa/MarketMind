import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const dashboard = read('../components/dashboard/Dashboard.module.css');
const parts = read('../components/dashboard/parts.jsx');
const globalCss = read('../app/globals.css');

describe('T-533 Dashboard v2 readability at 1366 and 1920', () => {
  // T-552 replaced the Indices table with one tile per index, so the T-533 column rules became tile rules.
  it('keeps the day range visible for every index and index names on one line at 1366 (T-552 tiles)', () => {
    expect(parts).toMatch(/data-testid="index-range"/);
    expect(dashboard).toMatch(/\.idxName\s*\{[^}]*white-space:\s*nowrap/);
    expect(dashboard).not.toMatch(/\.scrollX\s*\{/);   // no horizontal scroller to hide a column behind
  });

  it('the heatmap is a wide card of the template grid: its body scrolls inside, never a 28vh box (T-1402)', () => {
    // T-1765: its size comes from layout.json dashboardHeat (two columns wide on every grid it is drawn in)
    const heat = JSON.parse(read('../../config/ui/layout.json')).dashboardHeat;
    for (const at of [heat.default, heat.byCols['3'], heat.byCols['4']]) expect(at.w).toBe(2);
    expect(dashboard).not.toMatch(/\.heatScroll\s*\{[^}]*height:\s*28vh/);
  });

  it('uses sans for word-only KPI values', () => {
    expect(dashboard).toMatch(/\.kpi\[data-kpi='(?:sectors|needs)'\] b[^}]*font-family:\s*'IBM Plex Sans'/);
  });

  it('sets heatmap tile symbols from layout.json, never under 12 px (T-2507 H: square tiles, t2120)', () => {
    expect(dashboard).toMatch(/\.tileSym\s*\{[^}]*font-size:\s*var\(--heat-sym\)/);
    expect(JSON.parse(read('../../config/ui/layout.json')).dashboardHeat.tile.symPx).toBeGreaterThanOrEqual(12);
  });

  it('reserves no bottom band for a floating help control (T-1576: the page help is in the right rail foot)', () => {
    expect(globalCss).not.toMatch(/page-learning-help/);
    expect(globalCss).not.toMatch(/\.content-wrap\s*>\s*main\s*\{[^}]*padding-bottom:\s*56px/);
  });
});
