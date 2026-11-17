// T-3916 (17 Nov 2026 click audit: an Ideas detail with one card was one full-width card, 1,496 px at 1920; two cards
// were two half-width cards): the shared grid drew "never more columns than cards" (breakpoint.js gridColsFor's card
// count term). Now a grid with fewer cards than columns keeps the page's columns, so every card is one column wide (or
// the columns it asks for, capped by layout.json grid.spanMax) and the rest of the row stays empty. Fails on the old
// code: gridColsFor(breakCols, label, count, rules) returned the card count. Behaviour only, layout.json values.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {fluidCols, gridColsFor, pageColsCap, placeCards} from '../lib/ui-core/breakpoint.js';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const RULES = LAYOUT.grid;
const VIEW = LAYOUT.viewports;
// T-4030: the columns a page-wide grid's own width holds (the window less the page padding)
const widthCols = vp => fluidCols(vp.w - 2 * LAYOUT.pad, RULES.colMinW, LAYOUT.gap);

/** the share of the grid's width each card takes (its columns over the grid's columns) */
const shares = (label, vp, wants) => {
  const cols = gridColsFor(widthCols(vp), label, RULES);
  const {places} = placeCards(wants.map(() => 100), wants, cols, LAYOUT.gap, RULES);
  return {cols, shares: places.map(p => p.w / cols)};
};

describe('T-3916 a grid with few cards keeps the page\'s columns', () => {
  for (const vp of [VIEW.laptop, VIEW.desktop]) {
    for (const label of ['Ideas: detail', 'Trades · History: cards', 'News · India: cards']) {
      it(`${label} at ${vp.w}: one or two cards are each one column wide`, () => {
        const expected = Math.min(widthCols(vp), pageColsCap(label, RULES));
        for (const n of [1, 2]) {
          const {cols, shares: s} = shares(label, vp, Array(n).fill(1));
          expect(cols, `${n} card(s)`).toBe(expected);
          expect(cols).toBeGreaterThan(n);
          for (const share of s) expect(share).toBe(1 / expected);
        }
      });
    }
  }

  it('a lone wide card takes at most spanMax columns, never the full width of a multi-column grid', () => {
    const {cols, shares: s} = shares('Ideas: detail', VIEW.desktop, [2]);
    expect(s[0]).toBe(Math.min(2, RULES.spanMax[String(cols)]) / cols);
    expect(s[0]).toBeLessThan(1);
  });

  it('the card grid passes no card count to the column rule', () => {
    const src = readFileSync(path.join(WEB, 'components/ui/CardGrid.tsx'), 'utf8');
    expect(src).toMatch(/gridColsFor\(fluidCols\(fit\.w, LAYOUT\.grid\.colMinW, fit\.gap\), label, LAYOUT\.grid\)/);
  });
});
