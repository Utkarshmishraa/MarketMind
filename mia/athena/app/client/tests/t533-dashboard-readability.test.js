import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { describe, expect, it } from 'vitest';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const dashboard = read('../components/dashboard-v2/DashboardV2.module.css');
const parts = read('../components/dashboard-v2/parts.jsx');
const globalCss = read('../app/globals.css');

describe('T-533 Dashboard v2 readability at 1366 and 1920', () => {
  it('keeps Day range visible and index names on one line at 1366', () => {
    expect(parts).toContain('fromOpenCol');
    expect(dashboard).toMatch(/\.table th\[scope='row'\]\s*\{[^}]*white-space:\s*nowrap/);
    expect(dashboard).toMatch(/@media\s*\(max-width:\s*1440px\)[\s\S]*?\.fromOpenCol\s*\{\s*display:\s*none;?\s*\}/);
    expect(dashboard).toMatch(/@media\s*\(min-width:\s*1181px\)\s*and\s*\(max-width:\s*1440px\)[\s\S]*?\.band\s*\{[^}]*minmax\(560px,\s*1fr\)/);
  });

  it('stretches the heatmap to match the Indices card instead of a 28vh scroll box', () => {
    expect(dashboard).toMatch(/\.band\s*\{[^}]*align-items:\s*stretch/);
    expect(dashboard).toMatch(/\.heat\s*\{[^}]*flex:\s*1/);
    expect(dashboard).toMatch(/\.heatScroll\s*\{[^}]*flex:\s*1[^}]*min-height:\s*0/);
    expect(dashboard).not.toMatch(/\.heatScroll\s*\{[^}]*height:\s*28vh/);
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
