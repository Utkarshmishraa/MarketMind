// @vitest-environment node
// T-3948 (reopened, live 19 Nov 2026: with the search 'oil' on News the cards stayed as tall as before the search:
// Companies 760 px with 632 px empty; at 1920 'Today's ideas' 232 px around one 90 px line, 'Your trades and holdings'
// 427 px around 150 px). Root cause, measured in the live page: an elastic scroll card (T-4050) carries a height in
// pixels set by the levelling, so its own box does not change when its list does, and the grid's observer of the
// cards' sizes never fires; nothing placed the cards again after the search (folding any card did, and every card
// then took its right height). The grid now also watches each such card's list. Fails on the old code: no list was
// observed (watchLists did not exist). Stand-in elements, no layout.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {watchLists} from '../components/ui/CardGrid';

const WEB = path.resolve(path.dirname(fileURLToPath(import.meta.url)), '..');
const card = ({scroll = false, height = '', kids = []}) => {
  const body = {children: kids};
  return {style: {height}, hasAttribute: name => name === 'data-scroll' && scroll,
    querySelector: sel => (sel === ':scope > [data-card-body]' ? body : null), body};
};
const observer = () => {
  const seen = new Set();
  return {seen, observe: el => seen.add(el), unobserve: el => seen.delete(el)};
};

describe('T-3948 a card with a set height reports when its list changes', () => {
  it('watches the list of every scroll card and of every card that still carries a set height', () => {
    const rows = {id: 'rows'}, line = {id: 'line'}, note = {id: 'note'}, plain = {id: 'plain'};
    const cards = [card({scroll: true, height: '427px', kids: [rows, note]}),   // an elastic list
      card({scroll: false, height: '232px', kids: [line]}),                      // was a list before the search, still 232 px
      card({kids: [plain]})];                                                    // its own height: the card's size says it all
    const ro = observer();
    const watched = new Set();
    watchLists(ro, cards, watched);
    expect([...ro.seen]).toEqual([rows, note, line]);
    expect(ro.seen.has(plain)).toBe(false);
  });

  it('a replaced list is let go and its replacement watched; a second pass asks for nothing new', () => {
    const rows = {id: 'rows'}, empty = {id: 'empty'};
    const c = card({scroll: true, height: '375px', kids: [rows]});
    const ro = observer();
    const watched = new Set();
    watchLists(ro, [c], watched);
    c.body.children = [empty];            // the search left "Nothing here matches these filters"
    watchLists(ro, [c], watched);
    expect([...ro.seen]).toEqual([empty]);
    const calls = [];
    watchLists({observe: el => calls.push(el), unobserve: el => calls.push(el)}, [c], watched);
    expect(calls).toEqual([]);
  });

  it('a card that lost its height and its scroll is no longer watched', () => {
    const line = {id: 'line'};
    const c = card({scroll: false, height: '232px', kids: [line]});
    const ro = observer();
    const watched = new Set();
    watchLists(ro, [c], watched);
    c.style.height = '';                  // placed again: its own height
    watchLists(ro, [c], watched);
    expect(ro.seen.size).toBe(0);
  });

  it('the grid watches the lists on every placement, with the same observer that places the cards', () => {
    const src = readFileSync(path.join(WEB, 'components/ui/CardGrid.tsx'), 'utf8');
    expect(src).toMatch(/new ResizeObserver\(\(\) => place\(\)\)/);
    expect(src).toMatch(/if \(ro\) watchLists\(ro, els, watched\);/);
  });
});
