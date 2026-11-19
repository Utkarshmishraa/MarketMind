// Owner 19 Nov 2026 ("still many gaps are visible"; T-4229, T-4052, T-3948, T-3936): the card grid left the columns ragged.
// The placement put each card at the top of the column that ends highest, so one column ran on while the others ended
// 125-430 px short (Option chain at 1366 and 1673: 135-147 px under the left and middle columns while Direction ran on;
// Home at 1673 x 908: 428 px under the middle and right columns). The best fit (breakpoint.ts balanceColumns, run by
// levelColumns) moves a card to another column, or swaps two, while that makes the columns end closer together; the
// cards of a column keep the reading order and a card the viewer dragged stays where he put it. Behaviour only: the
// card heights below were measured on the live app on 19 Nov 2026 (own height of each card, in reading order), values
// from layout.json, no pixels. Fails on the old code: levelColumns only moved the tallest column's last card.
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {balanceColumns, levelColumns, placeCards} from '../lib/ui-core/breakpoint';
import {placedByViewer} from '../lib/ui-core/viewer-prefs';

const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;
const FILL = {fillMax: RULES.fillMax, moveCost: RULES.moveCost, holeMax: RULES.holeMax};

// measured on the live app, 19 Nov 2026 (height of each card, columns it asks for, in the page's reading order)
const LIVE = {
  option1366: {cols: 3, h: [487, 128, 150, 244, 128, 597, 128, 248, 139, 86], w: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1]},
  option1673: {cols: 3, h: [486, 127, 149, 207, 127, 580, 127, 214, 122, 85], w: [1, 1, 1, 1, 1, 1, 1, 1, 1, 1]},
  home1366: {cols: 3, h: [224, 270, 262, 459, 58, 202], w: [1, 2, 2, 1, 1, 2]},
  home1673: {cols: 4, h: [223, 263, 518, 573, 57, 199], w: [1, 2, 1, 1, 1, 1]},
};

const spread = ends => Math.max(...ends) - Math.min(...ends);
// `before` = the reading-order placement alone, `after` = the best fit; `rawBefore` / `rawAfter` are their ends before any
// card grows (fillMax 0), so the spread is the one the cards themselves leave
const run = (s, opts = {}) => {
  const placed = placeCards(s.h, s.w, s.cols, GAP, RULES).places;
  const at = (o) => levelColumns(placed, s.h, s.cols, GAP, {...FILL, ...o});
  return {before: at({move: false}), after: at(opts), rawBefore: at({move: false, fillMax: 0}), rawAfter: at({fillMax: 0})};
};
/** the cards of one column stay in the reading order, and never overlap */
// (a one-column card moved under a LATER wide card stands below it, so a page with wide cards checks no order)
function sane(places, heights, cols, order = true) {
  places.forEach((p, i) => {
    expect(p.col + p.w).toBeLessThanOrEqual(cols);
    places.forEach((q, j) => {
      if (j <= i) return;
      const shared = p.col < q.col + q.w && q.col < p.col + p.w;
      if (!shared) return;
      expect(q.top >= p.top + heights[i] + GAP || p.top >= q.top + heights[j] + GAP, `${i} and ${j} overlap`).toBe(true);
      if (p.w === 1 && q.w === 1 && order) expect(q.top, `${i} before ${j}`).toBeGreaterThan(p.top);   // reading order inside a column
    });
  });
}

describe('T-4229 the card grid is the best fit by height', () => {
  it('Option chain at 1366 and 1673: the columns end within fillMax of each other (was 125-130 px apart)', () => {
    for (const name of ['option1366', 'option1673']) {
      const s = LIVE[name];
      const {rawBefore, after} = run(s);
      expect(spread(rawBefore.ends), `${name} before`).toBeGreaterThan(100);
      expect(spread(after.ends), name).toBeLessThanOrEqual(RULES.fillMax);
      sane(after.places, s.h, s.cols);
      // the top row keeps the reading order from left to right (the Ladder first)
      expect(after.places.slice(0, 3).map(p => p.col), name).toEqual([0, 1, 2]);
    }
  });

  it('Home at 1673 x 908: the empty area under the middle and right columns is closed (was 428 px)', () => {
    const s = LIVE.home1673;
    const {rawBefore, after} = run(s);
    expect(spread(rawBefore.ends)).toBeGreaterThan(300);
    expect(spread(after.ends)).toBeLessThanOrEqual(RULES.fillMax);
    sane(after.places, s.h, s.cols);
  });

  it('Home at 1366 (wide cards): the columns never end further apart than the reading order drew them', () => {
    const s = LIVE.home1366;
    const {rawBefore, rawAfter, after} = run(s);
    expect(spread(rawAfter.ends)).toBeLessThanOrEqual(spread(rawBefore.ends));
    sane(after.places, s.h, s.cols, false);
  });

  it('a page that already ends together is drawn exactly in the reading order', () => {
    const heights = [200, 200, 200, 100, 100, 100];
    const wants = heights.map(() => 1);
    const placed = placeCards(heights, wants, 3, GAP, RULES).places;
    const {places} = levelColumns(placed, heights, 3, GAP, FILL);
    expect(places.map(p => [p.col, p.top])).toEqual(placed.map(p => [p.col, p.top]));
  });

  it('a card the viewer dragged stays where he put it', () => {
    const s = LIVE.option1673;
    const placed = placeCards(s.h, s.w, s.cols, GAP, RULES).places;
    const free = levelColumns(placed, s.h, s.cols, GAP, FILL).places;
    const moved = free.findIndex((p, i) => p.col !== placed[i].col);
    expect(moved).toBeGreaterThan(-1);
    const held = levelColumns(placed, s.h, s.cols, GAP, {...FILL, pinned: new Set([moved])}).places;
    expect(held[moved].col).toBe(placed[moved].col);
  });

  it('a folded card (a short height) is placed by its height: the best fit follows the measure', () => {
    const s = LIVE.option1673;
    const folded = s.h.map((h, i) => (i === 5 ? 30 : h));   // Direction by index folded
    const open = levelColumns(placeCards(s.h, s.w, 3, GAP, RULES).places, s.h, 3, GAP, FILL);
    const shut = levelColumns(placeCards(folded, s.w, 3, GAP, RULES).places, folded, 3, GAP, FILL);
    expect(shut.places.map(p => p.col)).not.toEqual(open.places.map(p => p.col));
    expect(spread(shut.ends)).toBeLessThanOrEqual(RULES.fillMax * 2);
    sane(shut.places, folded, 3);
  });

  it('the last card of a short column grows by the gap that is left, at most fillMax (never a tall empty card)', () => {
    const {places} = levelColumns([{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}], [400, 100], 2, GAP, {move: false, ...FILL});
    expect(places[1].fill).toBe(RULES.fillMax);
    const near = levelColumns([{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}], [400, 380], 2, GAP, {move: false, ...FILL}).places;
    expect(near[1].fill).toBe(20);
  });

  it('random pages: never an overlap, the reading order inside every column, the spread never grows, a wide card keeps its columns', () => {
    let seed = 29;
    const r = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (const cols of [2, 3, 4]) {
      for (let run2 = 0; run2 < 150; run2 += 1) {
        const n = 2 + Math.floor(r() * 14);
        const h = Array.from({length: n}, () => 40 + Math.round(r() * 700));
        const w = h.map(() => (r() < 0.2 ? 2 : 1));
        const s = {cols, h, w};
        const placed = placeCards(h, w, cols, GAP, RULES).places;
        const {rawBefore, rawAfter, after} = run(s);
        sane(after.places, h, cols, !w.some(x => x > 1));
        expect(spread(rawAfter.ends)).toBeLessThanOrEqual(spread(rawBefore.ends));
        after.places.forEach((p, i) => { if (p.w > 1) expect(p.col).toBe(placed[i].col); });
      }
    }
  });
});

describe('T-4229 balanceColumns and the viewer\'s own placement', () => {
  it('returns the places it was given when there is one column or one card', () => {
    expect(balanceColumns([{col: 0, top: 0, w: 1}], [100], 3, GAP)).toEqual([{col: 0, top: 0}]);
    expect(balanceColumns([{col: 0, top: 0, w: 1}, {col: 0, top: 108, w: 1}], [100, 100], 1, GAP).map(p => p.col)).toEqual([0, 0]);
  });

  it('placedByViewer: the cards outside the longest run that keeps the page\'s order are the ones he moved', () => {
    const page = ['a', 'b', 'c', 'd', 'e'];
    expect([...placedByViewer(page, page)]).toEqual([]);
    expect([...placedByViewer(['a', 'c', 'd', 'b', 'e'], page)]).toEqual(['b']);   // b dragged down
    expect([...placedByViewer(['e', 'a', 'b', 'c', 'd'], page)]).toEqual(['e']);   // e dragged to the top
  });
});
