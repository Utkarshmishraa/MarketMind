// T-2114 / T-2115: the one store of a viewer's fold and card-order choices (lib/ui-core/viewer-prefs.js). Old code: no
// fold was remembered (the Desk's Finished fold lived in component state and reset on every reload) and no card order
// existed, so every assertion below fails on it (the module did not exist).
import {describe, expect, it} from 'vitest';
import {FOLD_KEY, ORDER_KEY, applyOrder, moveBy, moveTo, newestTime, readFold, readOrder, writeFold, writeOrder} from '../lib/ui-core/viewer-prefs.js';
import M from '../lib/desk-logic/desk-model.js';
import {breakpointFor, gridCols} from '../lib/ui-core/breakpoint.js';
import {LAYOUT} from '../lib/ui-layout.js';

const memory = () => { const m = new Map(); return {getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v)), removeItem: k => m.delete(k), m}; };
const broken = {getItem() { throw new Error('SecurityError'); }, setItem() { throw new Error('QuotaExceededError'); }};

describe('T-2114 folds are remembered per viewer', () => {
  it('a fold reads its default until the viewer chooses, then the choice, under a versioned key', () => {
    const s = memory();
    expect(readFold(s, 'desk', 'option:watch', true)).toBe(true);
    expect(writeFold(s, 'desk', 'option:watch', false)).toBe(true);
    expect(readFold(s, 'desk', 'option:watch', true)).toBe(false);
    expect(readFold(s, 'desk', 'stock:watch', true), 'another lane keeps its own state').toBe(true);
    expect(FOLD_KEY).toMatch(/:v\d+$/);
    expect(JSON.parse(s.m.get(FOLD_KEY))).toEqual({'desk/option:watch': false});
  });
  it('a blocked or broken storage never throws: defaults apply and the write reports it was not kept', () => {
    expect(readFold(broken, 'trades', 'lane-open', true)).toBe(true);
    expect(writeFold(broken, 'trades', 'lane-open', false)).toBe(false);
    expect(readFold(null, 'trades', 'lane-open', false)).toBe(false);
    const junk = memory(); junk.setItem(FOLD_KEY, '{not json');
    expect(readFold(junk, 'trades', 'lane-open', true)).toBe(true);
  });
  it('Desk defaults: My trades and Ready to take open; Finished folded; on a phone Watch only folded too', () => {
    expect(M.FOLDED_BY_DEFAULT).toEqual(['watch', 'done']);   // owner 5 Nov: the paper line starts folded
    expect(M.FOLDED_ON_PHONE).toEqual(['watch', 'done']);
    for (const list of [M.FOLDED_BY_DEFAULT, M.FOLDED_ON_PHONE]) expect(list).not.toContain('active');
    expect(M.FOLDED_ON_PHONE).not.toContain('decide');
  });
  it('the newest time of a folded list is the latest readable one', () => {
    expect(newestTime(['2026-10-29T04:00:00Z', null, '2026-10-29T05:30:00Z', 'nonsense'])).toBe(Date.parse('2026-10-29T05:30:00Z'));
    expect(newestTime([1761714000])).toBe(1761714000 * 1000);
    expect(newestTime([])).toBeNull();
  });
});

describe('T-2115 card order is saved per viewer and grid', () => {
  const cards = ['a', 'b', 'c', 'd'].map(id => ({id}));
  it('saves, reads back and resets an order', () => {
    const s = memory();
    expect(readOrder(s, 'grid:Dashboard: cards')).toBeNull();
    writeOrder(s, 'grid:Dashboard: cards', ['c', 'a', 'b', 'd']);
    expect(readOrder(s, 'grid:Dashboard: cards')).toEqual(['c', 'a', 'b', 'd']);
    expect(readOrder(s, 'grid:System · Health: cards'), 'each grid has its own order').toBeNull();
    writeOrder(s, 'grid:Dashboard: cards', []);
    expect(readOrder(s, 'grid:Dashboard: cards')).toBeNull();
    expect(ORDER_KEY).toMatch(/:v\d+$/);
    expect(readOrder(broken, 'x')).toBeNull();
  });
  it('applies a saved order; a card the viewer never placed keeps the page slot; nothing is lost or doubled', () => {
    expect(applyOrder(cards, ['d', 'c', 'b', 'a']).map(c => c.id)).toEqual(['d', 'c', 'b', 'a']);
    // 'new' arrived after the viewer saved (an act-now card the page puts first): it stays first
    const withNew = [{id: 'new'}, ...cards];
    expect(applyOrder(withNew, ['b', 'a', 'gone']).map(c => c.id)).toEqual(['new', 'b', 'a', 'c', 'd']);
    expect(applyOrder(cards, null)).toBe(cards);
  });
  it('moves by drag target and by one keyboard step, clamped at the ends', () => {
    expect(moveTo(['a', 'b', 'c'], 'c', 0)).toEqual(['c', 'a', 'b']);
    expect(moveBy(['a', 'b', 'c'], 'a', -1)).toEqual(['a', 'b', 'c']);
    expect(moveBy(['a', 'b', 'c'], 'a', 1)).toEqual(['b', 'a', 'c']);
    expect(moveBy(['a', 'b', 'c'], 'x', 1)).toEqual(['a', 'b', 'c']);
  });
});

describe('T-2115 live check #25: a phone held sideways is a phone', () => {
  it('800 x 384 uses the phone layout (old code: the 1366 desktop layout, 296 px of content beside the rail)', () => {
    expect(breakpointFor(800, LAYOUT, 384)).toBe('phone');
    expect(gridCols(800, true, LAYOUT, 384)).toBe(1);
    expect(breakpointFor(800, LAYOUT), 'without a height: the width rule only').not.toBe('phone');
    expect(breakpointFor(1366, LAYOUT, 768)).toBe('1366');
    expect(breakpointFor(450, LAYOUT, 800)).toBe('phone');
    expect(breakpointFor(1366, LAYOUT, 420), 'a short desktop window keeps the desktop layout').toBe('1366');
  });
});
