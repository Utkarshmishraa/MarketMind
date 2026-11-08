// T-2491 (live check 30 Oct night, 1366x768: Backtest › Idea families with 2 families left the lower half of the page
// empty; News had its own copy of the width rule, T-2490): ONE shared rule (lib/ui-core/breakpoint fillRows) that lets a
// page's cards fill their rows at the drawn column count, used by CardGrid `fill` for News and Backtest › Idea families.
// Fails on the old code: fillRows did not exist, News computed its own widths (cardWidths) and Backtest kept the
// 'Long run by market trend' card one column wide beside two empty ones. Behaviour only, no pixels.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {fillRows} from '../lib/ui-core/breakpoint.js';

const WEB = path.join(__dirname, '..');
const read = rel => readFileSync(path.join(WEB, rel), 'utf8');

describe('T-2491 fillRows: few cards use the whole row', () => {
  it('one card takes the whole width; two share it (the first, most urgent, gets the odd column)', () => {
    expect(fillRows([1], 3)).toEqual([3]);
    expect(fillRows([1, 1], 3)).toEqual([2, 1]);
    expect(fillRows([1, 1], 4)).toEqual([2, 2]);
    expect(fillRows([1, 1, 1], 3)).toEqual([1, 1, 1]);
  });
  // T-2507: the trend split left the page (each idea type's drawer has it); Closest to passing is the last card
  it('Backtest › Idea types: ranked idea types (2 wide) + Closest fill row one; after "Needs a look" Closest takes row two', () => {
    expect(fillRows([2, 1], 3)).toEqual([2, 1]);
    expect(fillRows([1, 2, 1], 3)).toEqual([1, 2, 3]);
    // beside a list / 1600 px: 4 columns
    expect(fillRows([2, 1], 4)).toEqual([3, 1]);
  });
  it('a last short row stretches to the edge; full rows keep their widths', () => {
    expect(fillRows([1, 1, 1, 1, 1], 3)).toEqual([1, 1, 1, 2, 1]);
    expect(fillRows([1, 1, 1, 1], 3)).toEqual([1, 1, 1, 3]);
  });
  it('a card never asks for more than the grid has; the phone (one column) keeps one each', () => {
    expect(fillRows([2, 1], 1)).toEqual([1, 1]);
    expect(fillRows([5], 3)).toEqual([3]);
    expect(fillRows([undefined, 0, null], 2)).toEqual([1, 1, 2]);
    expect(fillRows([1, 1], null)).toEqual([1, 1]);
    expect(fillRows([], 3)).toEqual([]);
  });
  it('one rule: CardGrid applies it for `fill`; News and Backtest › Idea types (T-3273: FamiliesTab) ask for it; no page keeps its own copy', () => {
    expect(read('components/ui/CardGrid.tsx')).toMatch(/fill && cols \? fillRows\(/);
    expect(read('components/ui/PageLayout.tsx')).toMatch(/fill=\{fill\}/);
    expect(read('components/ai/news/NewsBoard.tsx')).toMatch(/<PageLayout [^>]*\bfill\b/);
    expect(read('components/backtesting/FamiliesTab.jsx')).toMatch(/<PageLayout label="Backtest · Idea types"[\s\S]*?\bfill \/>/);
    expect(read('components/ai/news/news-screens.ts')).not.toMatch(/cardWidths/);
  });
});
