// T-4030 (owner 17 Nov 2026 14:20: 'All pages ui must be dynamic so it can adjust to any screen size need not to
// hardcode at every width'): the shared card grid takes its columns from its OWN width and one minimum column width
// (layout.json grid.colMinW), capped by the page (grid.cols), never from a table of screen widths. The test walks grid
// widths from 360 to 2560 px (odd ones included) and checks the RULES: the column count from the minimum and the cap,
// no column under the minimum, no card wider than the span cap (never the whole row of a multi-column grid), the same
// count whatever the number of cards, no hole in a column, no last card stretched past grid.fillMax, and the first-paint
// CSS flow drawing the same count as the measured grid. Fails on the old code: fluidCols and grid.colMinW did not exist
// and the columns came from layout.json bp.*.cols.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {fluidCols, gridColsFor, levelColumns, pageColsCap, placeCards, spanLimit} from '../lib/ui-core/breakpoint.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const RULES = LAYOUT.grid;
const GAP = LAYOUT.gap;
const MIN = RULES.colMinW;
const LABELS = ['Research · Results: cards', 'Home: cards', 'News · India: cards', 'Ideas: detail', 'Trades · Open: cards'];
const WIDTHS = [360, 374, 390, 599, 600, 700, 851, 1000, 1023, 1024, 1100, 1250, 1280, 1366, 1440, 1536, 1600, 1700, 1920, 2240, 2560];
const colsFor = (label, width) => gridColsFor(fluidCols(width, MIN, GAP), label, RULES);

describe('T-4030 the card grid is fluid: its own width, one minimum, the page cap', () => {
  it('no width table is left in the layout config or the shared grid', () => {
    for (const bp of Object.values(LAYOUT.bp)) { expect(bp.cols).toBeUndefined(); expect(bp.kpis).toBeUndefined(); }
    expect(MIN).toBeGreaterThan(0);
    const grid = readFileSync(path.join(WEB, 'components/ui/CardGrid.tsx'), 'utf8');
    expect(grid).not.toMatch(/gridCols\(|fitCols|bp\[/);
    const css = readFileSync(path.join(WEB, 'lib/ui-core/ui.css'), 'utf8');
    expect(css).not.toMatch(/--cols-full|--cols-list|var\(--kpis\)/);
  });

  it('every grid width from 360 to 2560 px: the column count is the minimum-width count, capped by the page', () => {
    for (const label of LABELS) {
      const cap = pageColsCap(label, RULES);
      for (const w of WIDTHS) {
        const cols = colsFor(label, w);
        const at = `${label} at ${w} px`;
        expect(cols, at).toBe(Math.max(1, Math.min(cap, Math.floor((w + GAP) / (MIN + GAP)))));
        if (cols > 1) expect((w - (cols - 1) * GAP) / cols, at).toBeGreaterThanOrEqual(MIN);   // no column under the minimum
        if (cols < cap) expect((w - cols * GAP) / (cols + 1), at).toBeLessThan(MIN);           // one more would be too narrow
      }
    }
  });

  it('today\'s screens keep their columns (page width less its padding; beside the side menu at 1366: 2)', () => {
    const page = vw => vw - 2 * LAYOUT.pad;
    expect(colsFor('Home: cards', page(1366))).toBe(3);
    expect(colsFor('Research · Results: cards', page(1366))).toBe(3);
    expect(colsFor('Home: cards', page(1600))).toBe(4);
    expect(colsFor('Home: cards', page(1920))).toBe(4);
    expect(colsFor('Research · Results: cards', page(1920))).toBe(3);
    expect(colsFor('Ideas: detail', page(1366) - LAYOUT.bp['1366'].side - GAP)).toBe(2);
    expect(colsFor('Trades · Open: cards', page(LAYOUT.viewports.phone.w))).toBe(1);
  });

  it('at every width: no card wider than the span cap or the whole row, no hole, no stretch past fillMax, any card count', () => {
    let s = 5;
    const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    for (const w of WIDTHS) {
      const cols = colsFor('Research · Results: cards', w);
      for (let run = 0; run < 12; run += 1) {
        const n = 1 + Math.floor(r() * 10);
        const heights = Array.from({length: n}, () => 40 + Math.round(r() * 800));
        const wants = heights.map(() => (r() < 0.3 ? 2 + Math.floor(r() * 3) : 1));
        expect(colsFor('Research · Results: cards', w), `${w} px with ${n} cards`).toBe(cols);   // never fewer for few cards
        const placed = placeCards(heights, wants, cols, GAP, RULES).places;
        const {places} = levelColumns(placed, heights, cols, GAP, {fillMax: RULES.fillMax});
        const ends = new Array(cols).fill(0);
        const byTop = places.map((p, i) => [p, i]).sort((a, b) => a[0].top - b[0].top);   // down each column
        byTop.forEach(([p, i]) => {
          const at = `${w} px, card ${i}`;
          expect(p.w, at).toBeLessThanOrEqual(spanLimit(cols, RULES));
          if (cols > 1) expect(p.w, at).toBeLessThan(cols);
          expect(p.fill, at).toBeLessThanOrEqual(RULES.fillMax);
          for (let k = p.col; k < p.col + p.w; k += 1) {
            // no overlap and, for a one-column card, no hole above it in its column
            expect(p.top, at).toBeGreaterThanOrEqual(ends[k]);
            if (p.w === 1) expect(p.top - ends[k], at).toBe(0);
          }
          for (let k = p.col; k < p.col + p.w; k += 1) ends[k] = p.top + heights[i] + GAP;
        });
      }
    }
  });

  it('the first-paint CSS flow draws the same count as the measured grid at every width', () => {
    const css = readFileSync(path.join(WEB, 'lib/ui-core/ui.css'), 'utf8');
    expect(css).toMatch(/\.ui-grid\[data-grid-flow\] \{[^}]*repeat\(auto-fill, minmax\(max\(min\(var\(--col-min-w\), 100%\), calc\(\(100% - \(var\(--cols-max\) - 1\) \* var\(--gap\) - 1px\) \/ var\(--cols-max\)\)\), 1fr\)\)/);
    const tokens = readFileSync(path.join(WEB, 'app/ui-tokens.css'), 'utf8');
    expect(tokens).toContain(`--col-min-w: ${MIN}px;`);
    for (const label of LABELS) {
      const cap = pageColsCap(label, RULES);
      for (const w of WIDTHS) {
        // auto-fill: as many tracks of the minmax minimum as fit, one gap between
        const track = Math.max(Math.min(MIN, w), (w - (cap - 1) * GAP - 1) / cap);
        expect(Math.max(1, Math.floor((w + GAP) / (track + GAP))), `${label} at ${w} px`).toBe(colsFor(label, w));
      }
    }
  });
});
