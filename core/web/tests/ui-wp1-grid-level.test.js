// UI refinement X1 / X2 (review of 16 Nov 2026: Home left 185 px empty under column 1 above the full-width heatmap at
// 1366 and a 493 px hole at 1920; Option chain 205 px; Research about 440 px; News drew 4 cards in 4 columns). The rule:
// after the placement the columns are levelled and every column's last card is stretched to the common end, so the grid
// ends flush above a full row (T-3916 retired "never more columns than cards": t3916-grid-cols.test.js). Fails on the old code: levelColumns
// and gridColsFor did not exist and placeCards' ragged ends were drawn as they came. Behaviour only: mocked heights at
// the breakpoints of layout.json (1366, 1920, phone), no pixels.
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {fluidCols, gridColsFor, levelColumns, placeCards} from '../lib/ui-core/breakpoint.js';

const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;
const VIEW = LAYOUT.viewports;

// T-4030: a page-wide grid (the window less the page padding), its columns from its own width
const colsAt = (label, vp) => gridColsFor(fluidCols(vp.w - 2 * LAYOUT.pad, RULES.colMinW, GAP), label, RULES);

function level(heights, wants, cols) {
  const placed = placeCards(heights, wants, cols, GAP, RULES).places;
  return levelColumns(placed, heights, cols, GAP);
}

/** The hole above a full row: the px between the lowest and the highest column end after levelling. */
const hole = ends => Math.max(...ends) - Math.min(...ends);

/** The cards never overlap in a column (each card starts at or under the end of the one above it there). */
function noOverlap(places, heights) {
  const cells = [];
  places.forEach((p, i) => { for (let k = p.col; k < p.col + p.w; k += 1) cells.push({k, top: p.top, end: p.top + heights[i] + GAP}); });
  for (const a of cells) for (const b of cells) {
    if (a === b || a.k !== b.k) continue;
    if (a.top < b.end && b.top < a.end) return false;
  }
  return true;
}

// Home at 1366, measured in the review: 12 cards, ends 1139 / 1299 / 1247 before the heatmap
const HOME = [260, 300, 210, 180, 240, 190, 330, 120, 160, 200, 140, 220];

describe('UI refinement X1: the columns are levelled before a full row', () => {
  it('Home at 1366 and 1920: the grid ends flush (no hole over holeMax above the heatmap)', () => {
    for (const vp of [VIEW.laptop, VIEW.desktop]) {
      const cols = colsAt('Home: cards', vp);
      const {places, ends} = level(HOME, HOME.map(() => 1), cols);
      expect(hole(ends), `${vp.w}`).toBeLessThanOrEqual(RULES.holeMax);
      expect(hole(ends), `${vp.w} filled`).toBe(0);
      expect(noOverlap(places, HOME)).toBe(true);
    }
  });

  it('a ragged placement is levelled: the tallest column\'s last card moves when that narrows the spread', () => {
    // three columns, one very short: the long column's last one-column card goes to it
    const heights = [600, 100, 100, 300, 300];
    const placed = [{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}, {col: 2, top: 0, w: 1},
      {col: 0, top: 600 + GAP, w: 1}, {col: 1, top: 100 + GAP, w: 1}];
    const {places, ends} = levelColumns(placed, heights, 3, GAP);
    expect(places[3]).toMatchObject({col: 2, top: 100 + GAP});
    expect(hole(ends)).toBe(0);
    expect(noOverlap(places, heights)).toBe(true);
  });

  it('every column\'s last card is stretched to the common end; the other cards keep their own height', () => {
    const heights = [400, 200, 150];
    const {places} = levelColumns([{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}, {col: 2, top: 0, w: 1}], heights, 3, GAP, {move: false});
    expect(places.map(p => p.fill)).toEqual([0, 200, 250]);
  });

  it('a kept flow (move: false) never moves a card across columns', () => {
    const placed = [{col: 0, top: 0, w: 1}, {col: 0, top: 300, w: 1}, {col: 1, top: 0, w: 1}];
    const {places} = levelColumns(placed, [292, 292, 50], 2, GAP, {move: false});
    expect(places.map(p => p.col)).toEqual([0, 0, 1]);
  });

  it('random pages with wide cards: never an overlap, never a card past the grid, the spread never grows', () => {
    let s = 7;
    const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    for (const cols of [1, 2, 3, 4]) {
      for (let run = 0; run < 80; run += 1) {
        const n = 2 + Math.floor(r() * 14);
        const heights = Array.from({length: n}, () => 40 + Math.round(r() * 700));
        const wants = heights.map(() => (r() < 0.25 ? 2 : 1));
        const placed = placeCards(heights, wants, cols, GAP, RULES).places;
        const before = new Array(cols).fill(0);
        placed.forEach((p, i) => { for (let k = p.col; k < p.col + p.w; k += 1) before[k] = Math.max(before[k], p.top + heights[i] + GAP); });
        const {places} = levelColumns(placed, heights, cols, GAP);
        expect(noOverlap(places, heights)).toBe(true);
        const raw = new Array(cols).fill(0);
        places.forEach((p, i) => {
          expect(p.col + p.w).toBeLessThanOrEqual(cols);
          for (let k = p.col; k < p.col + p.w; k += 1) raw[k] = Math.max(raw[k], p.top + heights[i] + GAP);
        });
        expect(hole(raw)).toBeLessThanOrEqual(hole(before));
      }
    }
  });

  it('a phone is one column: nothing moves, nothing is stretched', () => {
    const cols = colsAt('Home: cards', VIEW.phone);
    expect(cols).toBe(1);
    const {places} = level(HOME, HOME.map(() => 1), cols);
    expect(places.every(p => p.col === 0 && p.fill === 0)).toBe(true);
  });
});

describe('the page\'s columns (owner 16 Nov 2026; T-3916: whatever its number of cards)', () => {
  it('3 per screen, 4 at most on a light page, 1 on a phone', () => {
    expect(colsAt('Research · Results: cards', VIEW.desktop)).toBe(3);
    expect(colsAt('Home: cards', VIEW.desktop)).toBe(4);
    expect(colsAt('System · Health: cards', VIEW.laptop)).toBe(3);
    expect(colsAt('Home: cards', VIEW.phone)).toBe(1);
    expect(gridColsFor(null, 'Home', RULES)).toBe(null);   // before the width is known: the CSS flow
  });
});
