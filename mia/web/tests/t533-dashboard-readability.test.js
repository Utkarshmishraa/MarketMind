import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const dashboard = read('../components/dashboard/Dashboard.module.css');
const parts = read('../components/dashboard/parts.jsx');
const globalCss = read('../app/globals.css');
const page = read('../components/dashboard/Dashboard.jsx');
const uiCss = read('../lib/ui-core/ui.css');

describe('T-533 Dashboard v2 readability at 1366 and 1920', () => {
  // T-552 replaced the Indices table with one tile per index, so the T-533 column rules became tile rules.
  it('keeps the day range visible for every index and index names on one line at 1366 (T-552 tiles)', () => {
    expect(parts).toMatch(/data-testid="index-range"/);
    expect(dashboard).toMatch(/\.idxName\s*\{[^}]*white-space:\s*nowrap/);
    expect(dashboard).not.toMatch(/\.scrollX\s*\{/);   // no horizontal scroller to hide a column behind
  });

  it('stretches the heatmap to its cell instead of a 28vh scroll box (T-552 board grid)', () => {
    // T-1402: the heatmap is a 2 x 2 card of the one-layout grid; the template's card body fills the cell and scrolls
    // inside it (ui.css .ui-card-body flex 1, min-height 0, overflow auto), so the heatmap itself is never a fixed box
    expect(page).toMatch(/\{id: 'heat', title: `\$\{universe\.name \|\| 'Index'\} heatmap`, w: 2, h: 2,/);
    expect(uiCss).toMatch(/\.ui-card-body\s*\{[^}]*overflow:\s*auto;[^}]*flex:\s*1;\s*min-height:\s*0/);
    expect(dashboard).toMatch(/\.heat\s*\{[^}]*min-height:\s*0/);
    expect(dashboard).not.toMatch(/\.heat(?:Scroll)?\s*\{[^}]*height:\s*28vh/);
  });

  it('uses sans for word-only KPI values and vertically centers index cells', () => {
    expect(dashboard).toMatch(/\.kpi\[data-kpi='(?:sectors|needs)'\] b[^}]*font-family:\s*'IBM Plex Sans'/);
    expect(dashboard).toMatch(/\.table th, \.table td\s*\{[^}]*vertical-align:\s*middle/);
  });

  it('sets heatmap tile symbols to 13 px', () => {
    expect(dashboard).toMatch(/\.tileSym\s*\{[^}]*font-size:\s*13px/);
  });

  it('keeps the fixed help control outside the last row of each main scroller', () => {
    expect(globalCss).toMatch(/\.page-learning-help\s*\{[^}]*right:\s*16px;\s*bottom:\s*16px/);
    expect(globalCss).toMatch(/\.viewport-layout:has\(\.page-learning-help\)[^{]*\.content-wrap\s*>\s*main\s*\{[^}]*padding-bottom:\s*56px/);
  });
});
