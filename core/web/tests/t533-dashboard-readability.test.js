import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { describe, expect, it } from 'vitest';
import { RangeBar } from '../components/dashboard/parts.jsx';

const read = (relative) => readFileSync(fileURLToPath(new URL(relative, import.meta.url)), 'utf8');
const dashboard = read('../components/dashboard/Dashboard.module.css');
const layout = JSON.parse(read('../../config/ui/layout.json'));

describe('T-533 Dashboard v2 readability at 1366 and 1920', () => {
  // T-552 replaced the Indices table with one tile per index, so the T-533 column rules became tile rules. T-3380: the
  // range is checked on the drawn bar (it was a regex over parts.jsx); the old scroller / 28vh / help-band absences
  // guarded deleted code and went (the browser specs t1394-dashboard and t1081-phone-overflow measure the page).
  it('keeps the day range readable for every index: today, the open and yesterday in words, the bar always drawn', () => {
    const html = renderToStaticMarkup(createElement(RangeBar, { low: 22497.7, high: 22778.05, last: 22687.65, open: 22710, prevHigh: 22800, prevLow: 22400 }));
    expect(html).toContain('data-testid="index-range"');
    expect(html).toMatch(/aria-label="Today 22,497\.70 to 22,778\.05, open 22,710\.00, yesterday 22,400\.00 to 22,800\.00; the solid mark is where it trades now"/);
    expect(html).toContain('data-testid="open-marker"');
    expect(html).toContain('data-testid="yesterday-high"');
    // no answer yet: the bar still says the range is unavailable, never a missing column
    expect(renderToStaticMarkup(createElement(RangeBar, { low: null, high: null, last: null }))).toMatch(/aria-label="Day range unavailable" data-testid="index-range"/);
  });

  it('the heatmap is a wide card of the template grid (T-1402; T-1765: its size comes from layout.json dashboardHeat)', () => {
    const heat = layout.dashboardHeat;
    for (const at of [heat.default, heat.byCols['3'], heat.byCols['4']]) expect(at.w).toBe(2);
  });

  it('sets heatmap tile symbols from layout.json, never under 12 px (T-2507 H: square tiles, t2120)', () => {
    expect(dashboard).toMatch(/\.tileSym\s*\{[^}]*font-size:\s*var\(--heat-sym\)/);
    expect(layout.dashboardHeat.tile.symPx).toBeGreaterThanOrEqual(12);
  });
});
