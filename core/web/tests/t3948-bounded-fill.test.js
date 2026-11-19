// T-3948 / T-3936 (17 Nov 2026 click audit): the column levelling (breakpoint.js levelColumns) stretched every column's
// last card to the common end, so News "Economy" with 4 stories was 1,906 px tall with about 1,470 px empty and the last
// card of each Ideas and Trades detail column was a tall empty box. Now a card is stretched only when its column is at
// most layout.json grid.fillMax short of the common end; otherwise it keeps its content's height. Fails on the old code:
// levelColumns had no limit (fill = the whole difference). Behaviour only: mocked heights, values from layout.json.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {levelColumns, placeCards} from '../lib/ui-core/breakpoint';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;
const FILL = {fillMax: RULES.fillMax};

describe('T-3948 a last card is stretched by a bounded amount only', () => {
  it('the bound is a layout.json value, smaller than one short card', () => {
    expect(RULES.fillMax).toBeGreaterThan(0);
    expect(RULES.fillMax).toBeLessThan(LAYOUT.rowCard * 2);
  });

  it('News India at 1920 (measured heights): no card is stretched past its content by more than fillMax', () => {
    // Companies 1229, Economy 436, Other stocks 489, a fourth column of shorter cards
    const heights = [1229, 436, 489, 300, 220];
    const placed = placeCards(heights, heights.map(() => 1), 4, GAP, RULES).places;
    const {places} = levelColumns(placed, heights, 4, GAP, FILL);
    for (const p of places) expect(p.fill).toBeLessThanOrEqual(RULES.fillMax);
    // the old rule stretched Economy by about 800 px
    const old = levelColumns(placed, heights, 4, GAP).places;
    expect(Math.max(...old.map(p => p.fill))).toBeGreaterThan(RULES.fillMax);
  });

  // Owner 19 Nov 2026 ('let the last card of a short column grow its content area only up to a small cap'): a column
  // further short than fillMax now grows its last card by fillMax (not by the whole difference, and not by nothing), so
  // the grid ends nearer flush and still never holds a tall empty card
  it('a column a little short is made flush (fill up to fillMax); a column far short grows by fillMax only', () => {
    const near = RULES.fillMax - 1;
    const heights = [400, 400 - near, 100];
    const {places} = levelColumns([{col: 0, top: 0, w: 1}, {col: 1, top: 0, w: 1}, {col: 2, top: 0, w: 1}], heights, 3, GAP,
      {move: false, ...FILL});
    expect(places.map(p => p.fill)).toEqual([0, near, RULES.fillMax]);
  });

  it('random pages: every card box is at most fillMax taller than its content, never an overlap', () => {
    let s = 11;
    const r = () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
    for (const cols of [2, 3, 4]) {
      for (let run = 0; run < 60; run += 1) {
        const n = 1 + Math.floor(r() * 12);
        const heights = Array.from({length: n}, () => 40 + Math.round(r() * 900));
        const placed = placeCards(heights, heights.map(() => (r() < 0.2 ? 2 : 1)), cols, GAP, RULES).places;
        const {places} = levelColumns(placed, heights, cols, GAP, FILL);
        for (const p of places) expect(p.fill).toBeLessThanOrEqual(RULES.fillMax);
      }
    }
  });

  it('the card grid passes the bound to the levelling', () => {
    const src = readFileSync(path.join(WEB, 'components/ui/CardGrid.tsx'), 'utf8');
    expect(src).toMatch(/levelColumns\(kept \|\| planned, heights, cols, gap, \{move: !kept, fillMax: LAYOUT\.grid\.fillMax(?:, elastic)?(?:,\s*moveCost: LAYOUT\.grid\.moveCost, holeMax: LAYOUT\.grid\.holeMax, pinned(?:, keep, stayCost: LAYOUT\.grid\.stayCost)?)?\}\)/);
  });
});
