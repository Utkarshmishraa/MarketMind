// T-1397: the shared layout core (mia/web/lib/ui-core) used by the web app and the Desk. Behaviour checks; layout
// numbers come from the one config (mia/web/lib/ui-layout.js, generated from mia/config/ui/layout.json).
import {readFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '@/lib/ui-layout.js';
import {layoutCards} from '@/lib/ui-core/layout-cards.js';
import {ageChip, quoteStaleLimit, coarseDuration} from '@/lib/ui-core/age.js';
import {kpiQty, kpiMoney, sentenceMoney, MINUS, NO_VALUE} from '@/lib/ui-core/money.js';
import {ageOf, durationText} from '@/lib/ui-core/age.js';
import {kpiState, changeTone} from '@/lib/ui-core/kpi-state.js';
import {breakpointFor, kpiCount, gridCols, fitCols} from '@/lib/ui-core/breakpoint.js';
import {clipCard, isListCard} from '@/lib/ui-core/card-scroll.js';

const CORE = fileURLToPath(new URL('../../lib/ui-core/', import.meta.url));
const cards = (n, extra = {}) => Array.from({length: n}, (_, i) => ({id: `c${i + 1}`, ...extra}));

// every cell of the cols x rows grid is covered by exactly one placed card
function cellMap(placed, cols) {
  const grid = Array.from({length: LAYOUT.rows}, () => Array(cols).fill(null));
  for (const p of placed) {
    for (let r = p.r0; r < p.r0 + p.h; r++) {
      for (let c = p.c0; c < p.c0 + p.w; c++) {
        expect(r).toBeLessThan(LAYOUT.rows);
        expect(c).toBeLessThan(cols);
        expect(grid[r][c], `cell ${r},${c} used twice`).toBeNull();
        grid[r][c] = p.card.id;
      }
    }
  }
  return grid;
}

describe('layoutCards', () => {
  const cols = LAYOUT.bp['1366'].cols.full;

  it('shows at most maxCards slots and puts the rest behind "More (n)"', () => {
    const placed = layoutCards(cards(LAYOUT.maxCards + 2), cols, LAYOUT);
    expect(placed.length).toBeLessThanOrEqual(LAYOUT.maxCards);
    const more = placed.find(p => p.card.more);
    const shown = placed.filter(p => !p.card.more).length;
    expect(more.card.title).toBe(`More (${LAYOUT.maxCards + 2 - shown})`);
    expect(more.card.cards.map(c => c.id)).toEqual(cards(LAYOUT.maxCards + 2).slice(shown).map(c => c.id));
  });

  it('leaves no blank cell when there are enough cards (cards grow down into free cells)', () => {
    for (const n of [1, 3, 5, 7, LAYOUT.maxCards, LAYOUT.maxCards + 5]) {
      const grid = cellMap(layoutCards(cards(n), cols, LAYOUT), cols);
      const used = grid.flat().filter(Boolean).length;
      expect(used, `${n} cards`).toBe(n >= cols ? cols * LAYOUT.rows : n * LAYOUT.rows);
    }
  });

  it('few cards fill their column to the full grid height', () => {
    const placed = layoutCards(cards(cols), cols, LAYOUT);
    expect(placed.map(p => p.h)).toEqual(Array(cols).fill(LAYOUT.rows));
  });

  it('places in reading order, first fit, and keeps wide and tall cards', () => {
    const placed = layoutCards([{id: 'chart', w: 2, h: 2}, {id: 'a'}, {id: 'b'}, {id: 'c'}], cols, LAYOUT);
    expect(placed[0]).toMatchObject({r0: 0, c0: 0, w: 2});
    expect(placed[0].h).toBeGreaterThanOrEqual(2);
    expect(placed[1]).toMatchObject({r0: 0, c0: 2});
    cellMap(placed, cols);
  });

  it('never makes a card wider than the grid and gives a tall card one row when two do not fit', () => {
    const placed = layoutCards([{id: 'wide', w: 9}], 2, LAYOUT);
    expect(placed[0].w).toBe(2);
    const full = layoutCards([...cards(2 * (LAYOUT.rows - 1)), {id: 'tall', h: 2}], 2, LAYOUT);
    const tall = full.find(p => p.card.id === 'tall');
    expect(tall).toMatchObject({r0: LAYOUT.rows - 1, h: 1});
  });

  it('does not grow a nogrow card or the More card, and does not change its input', () => {
    const input = [{id: 'fixed', nogrow: true}, ...cards(LAYOUT.maxCards + 3)];
    const copy = JSON.parse(JSON.stringify(input));
    const placed = layoutCards(input, cols, LAYOUT);
    expect(placed.find(p => p.card.id === 'fixed').h).toBe(1);
    expect(placed.find(p => p.card.more).h).toBe(1);
    expect(input).toEqual(copy);
    const pair = layoutCards([{id: 'fixed', nogrow: true}, {id: 'free'}], cols, LAYOUT);
    expect(pair.map(p => [p.card.id, p.h])).toEqual([['fixed', 1], ['free', LAYOUT.rows]]);
  });

  it('returns nothing for no cards or no columns', () => {
    expect(layoutCards([], cols, LAYOUT)).toEqual([]);
    expect(layoutCards(cards(3), 0, LAYOUT)).toEqual([]);
  });
});

describe('money', () => {
  it('KPI values use the rupee sign, Indian grouping, a true minus and an optional plus', () => {
    expect(kpiMoney(42264)).toBe('₹42,264');
    expect(kpiMoney(-2161)).toBe(`${MINUS}₹2,161`);
    expect(kpiMoney(4821, {sign: true})).toBe('+₹4,821');
    expect(kpiMoney(4821)).toBe('₹4,821');
    expect(kpiMoney(625.4)).toBe('₹625');
    expect(kpiMoney(0, {sign: true})).toBe('₹0');
  });

  it('T-1533: KPI counts are compact like money, without the rupee sign (old: "79,78,230 contracts")', () => {
    expect(kpiQty(7978230)).toBe('79.8 L');
    expect(kpiQty(99999)).toBe('99,999');
    expect(kpiQty(125000000)).toBe('12.5 Cr');
    expect(kpiQty(-150000, {sign: true})).toBe(`${MINUS}1.5 L`);
    expect(kpiQty(0)).toBe('0');
    expect(kpiQty(null)).toBe(NO_VALUE);
  });

  it('KPI values stay compact (lakh / crore) and inside the KPI text budget', () => {
    expect(kpiMoney(99999)).toBe('₹99,999');
    expect(kpiMoney(150000)).toBe('₹1.5 L');
    expect(kpiMoney(1243000)).toBe('₹12.4 L');
    expect(kpiMoney(-12500000)).toBe(`${MINUS}₹1.25 Cr`);
    expect(kpiMoney(9999999)).toBe('₹1 Cr');
    for (const v of [-99999, 99999, -9999999, 9876543210, -9876543210]) {
      expect(kpiMoney(v, {sign: true}).length, String(v)).toBeLessThanOrEqual(LAYOUT.text.kpiValueMax);
    }
  });

  it('sentences use "Rs" and the full amount', () => {
    expect(sentenceMoney(42264)).toBe('Rs 42,264');
    expect(sentenceMoney(-625)).toBe(`${MINUS}Rs 625`);
    expect(sentenceMoney(750, {sign: true})).toBe('+Rs 750');
    expect(sentenceMoney(1243000)).toBe('Rs 12,43,000');
  });

  it('a missing amount is a dash, never "₹NaN" or "₹0"', () => {
    for (const v of [null, undefined, NaN, '42', Infinity]) {
      expect(kpiMoney(v)).toBe(NO_VALUE);
      expect(sentenceMoney(v)).toBe(NO_VALUE);
    }
  });
});

describe('age', () => {
  const now = Date.parse('2026-10-23T10:00:00+05:30');
  const at = s => new Date(now - s * 1000).toISOString();

  it('fresh values read as a short age', () => {
    expect(ageOf({asOf: at(7), now, staleAfterS: 30})).toEqual({state: 'fresh', seconds: 7, text: '7 s', tone: 'info'});
    expect(ageOf({asOf: now - 180000, now, staleAfterS: 600}).text).toBe('3 min');
    expect(durationText(7200)).toBe('2 h');
    expect(durationText(3 * 86400 + 5)).toBe('3 d');
  });

  it('over the budget a value says STALE in amber, over three times in red', () => {
    expect(ageOf({asOf: at(180), now, staleAfterS: 120})).toMatchObject({state: 'stale', text: 'STALE 3 min', tone: 'act'});
    expect(ageOf({asOf: at(400), now, staleAfterS: 120})).toMatchObject({state: 'stale', tone: 'crit'});
  });

  it('a missing or unreadable time is "Not available"; market closed reads "close"; skew is never negative', () => {
    for (const asOf of [null, undefined, '', 'not a time']) {
      expect(ageOf({asOf, now, staleAfterS: 30})).toMatchObject({state: 'unavailable', text: 'Not available'});
    }
    expect(ageOf({asOf: at(5000), now, staleAfterS: 30, closed: true})).toMatchObject({state: 'closed', text: 'close'});
    expect(ageOf({asOf: now + 2000, now, staleAfterS: 30})).toMatchObject({state: 'fresh', seconds: 0, text: '0 s'});
    expect(ageOf({asOf: new Date(now - 1000), now: new Date(now), staleAfterS: 30}).text).toBe('1 s');
  });
});

describe('kpiState', () => {
  const rules = [{op: '>', value: 0, state: 'crit', word: 'At the stop'}, {op: '==', value: 0, state: 'ok'}];

  it('the first matching rule sets the colour state and its word', () => {
    expect(kpiState({value: 2, rules})).toEqual({state: 'crit', word: 'At the stop', greyed: false});
    expect(kpiState({value: 0, rules})).toEqual({state: 'ok', word: 'Fine', greyed: false});
    expect(kpiState({value: -1, rules})).toEqual({state: 'info', word: 'Info', greyed: false});
  });

  it('a stale or unavailable value never looks fine', () => {
    expect(kpiState({value: 0, rules, age: {state: 'stale'}})).toEqual({state: 'act', word: 'STALE', greyed: true});
    expect(kpiState({value: 0, rules, age: {state: 'unavailable'}})).toEqual({state: 'info', word: 'Not available', greyed: true});
    expect(kpiState({value: 0, rules, age: {state: 'fresh'}}).state).toBe('ok');
  });

  it('rejects an unknown rule instead of guessing', () => {
    expect(() => kpiState({value: 1, rules: [{op: '~', value: 0, state: 'ok'}]})).toThrow(/unknown op/);
    expect(() => kpiState({value: 1, rules: [{op: '>', value: 0, state: 'green'}]})).toThrow(/unknown state/);
  });

  it('change tone: blue / orange for price direction, green / red for money', () => {
    expect([changeTone(1.2), changeTone(-0.4), changeTone(0)]).toEqual(['up', 'down', 'info']);
    expect([changeTone(500, 'money'), changeTone(-500, 'money')]).toEqual(['ok', 'crit']);
  });
});

describe('breakpoints from the one layout config', () => {
  it('maps screen widths to breakpoints, KPI counts and grid columns', () => {
    const {laptop, desktop, phone} = LAYOUT.viewports;
    expect(breakpointFor(laptop.w, LAYOUT)).toBe('1366');
    expect(breakpointFor(desktop.w, LAYOUT)).toBe('1920');
    expect(breakpointFor(1700, LAYOUT)).toBe('1600');
    expect(breakpointFor(phone.w, LAYOUT)).toBe('phone');
    expect(breakpointFor(1024, LAYOUT)).toBe('1366');
    expect(kpiCount(laptop.w, LAYOUT)).toBe(LAYOUT.bp['1366'].kpis);
    expect(kpiCount(desktop.w, LAYOUT)).toBe(LAYOUT.bp['1920'].kpis);
    expect(gridCols(laptop.w, true, LAYOUT)).toBe(LAYOUT.bp['1366'].cols.list);
    expect(gridCols(phone.w, false, LAYOUT)).toBe(LAYOUT.bp.phone.cols);
  });

  it('T-1643 fits the columns to the grid width: no card narrower than the minimum', () => {
    expect(fitCols(3, 523, 250, 8)).toBe(2);   // the 851 px Dashboard grid: two columns, not three of 169 px
    expect(fitCols(2, 297, 250, 8)).toBe(1);   // beside the Trades list at 851 px
    expect(fitCols(3, 1070, 250, 8)).toBe(3);  // the breakpoint's count is the most it draws
    expect(fitCols(2, 100, 250, 8)).toBe(1);   // never fewer than one
    expect(fitCols(3, 0, 250, 8)).toBe(3);     // width not known yet: the breakpoint's count
  });

  it('the layout config is read-only at runtime', () => {
    expect(Object.isFrozen(LAYOUT) && Object.isFrozen(LAYOUT.bp['1366'].cols)).toBe(true);
  });
});

describe('the core is loadable by the Desk as plain static ES modules', () => {
  it('has no imports (but a sibling core file), no DOM, no network and no bundler-only syntax', () => {
    const files = readdirSync(CORE).filter(f => f.endsWith('.js'));
    // T-1473: + the shared plain words; T-1513: + the no-inner-scroll rule; T-1512: + the card-detail formatter (it imports
    // its sibling plain-words.js)
    // T-1528: + the NIFTY plan words (it imports its sibling age.js); T-1405 c: + the memo comparators' one equality
    expect(files.sort()).toEqual(['age.js', 'breakpoint.js', 'card-scroll.js', 'fact-format.js', 'kpi-state.js', 'layout-cards.js', 'money.js', 'nifty-plan.js', 'plain-words.js', 'same-data.js']);
    for (const f of files) {
      const src = readFileSync(join(CORE, f), 'utf8');
      // the one import form a static Desk page can load: a sibling file of this folder by its relative path
      for (const m of src.matchAll(/^\s*import\b.*$/gm)) expect(m[0], f).toMatch(/^\s*import \{[^}]+\} from '\.\/[a-z-]+\.js';$/);
      expect(src.replace(/^\s*import \{[^}]+\} from '\.\/[a-z-]+\.js';$/gm, ''), f).not.toMatch(/^\s*import\b|require\(|\bdocument\.|\bwindow\.|\bfetch\(|localStorage|process\.env|@\//m);
      expect(src, f).toMatch(/^export (function|const) /m);
    }
  });
});

// T-1445: what an age shows (no seconds, nothing while fresh) and T-1431: the one stale-limit reader.
describe('ageChip (T-1445)', () => {
  const now = Date.parse('2026-10-23T12:03:00+05:30');
  const ago = (s) => now - s * 1000;
  it('fresh: no chip, the exact time for the tooltip', () => {
    expect(ageChip({asOf: ago(7), now, staleAfterS: 120})).toMatchObject({chip: '', exact: 'updated 12:02:53'});
  });
  it('stale: minutes, never seconds', () => {
    expect(ageChip({asOf: ago(130), now, staleAfterS: 120}).chip).toBe('STALE · 2 min');
    expect(ageChip({asOf: ago(121), now, staleAfterS: 120}).chip).toBe('STALE · 2 min');
    expect(ageChip({asOf: ago(3 * 3600), now, staleAfterS: 120}).chip).toBe('STALE · 3 h');
    expect(coarseDuration(59)).toBe('1 min');
  });
  it('closed and unknown', () => {
    expect(ageChip({asOf: Date.parse('2026-10-23T15:30:00+05:30'), now: Date.parse('2026-10-23T18:00:00+05:30'), closed: true}).chip).toBe('Closed · 15:30');
    expect(ageChip({asOf: null, now}).chip).toBe('No data');
  });
});
describe('quoteStaleLimit (T-1431)', () => {
  it('a positive number of seconds, else null (never a guess)', () => {
    expect(quoteStaleLimit({staleSeconds: 120})).toBe(120);
    expect(quoteStaleLimit({staleSeconds: '60'})).toBe(60);
    for (const bad of [null, undefined, {}, {staleSeconds: null}, {staleSeconds: 0}, {staleSeconds: 'x'}]) expect(quoteStaleLimit(bad)).toBeNull();
  });
});
describe('layoutCards content awareness (grow before scroll)', () => {
  const L = {rows: 4, maxCards: 10};
  const cards = (needs) => needs.map((need, i) => ({id: `c${i}`, w: 1, h: 1, nogrow: true, need}));
  it('a card whose content needs 3 rows gets 3 rows when the column has room', () => {
    const r = layoutCards(cards([3]), 1, L);
    expect(r[0].h).toBe(3);
  });
  it('a wish that would push another card out is dropped, longest need first', () => {
    const r = layoutCards(cards([4, 1, 1, 1, 1]), 1, L);
    expect(r.filter((p) => !p.card.more).map((p) => p.card.id)).toEqual(['c0', 'c1', 'c2']);   // the plain layout: three cards and More (2); c0's 4-row wish would hide more
    expect(r.find((p) => p.card.id === 'c0').h).toBe(1);
  });
  it('no need given: the plain layout', () => {
    expect(layoutCards(cards([undefined, undefined]), 1, L).map((p) => p.h)).toEqual([1, 1]);
  });
});
describe('card-scroll: the one no-inner-scroll rule (T-1513)', () => {
  // a minimal element: scroll / client heights, attributes, computed overflow-y, children (node: no DOM here)
  const box = (sh, ch, oy = 'visible', kids = [], attrs = {}) => {
    const a = new Map(Object.entries(attrs));
    const el = {scrollHeight: sh, clientHeight: ch, oy, kids,
      hasAttribute: (k) => a.has(k), setAttribute: (k, v) => a.set(k, String(v)), removeAttribute: (k) => a.delete(k), getAttribute: (k) => a.get(k) ?? null,
      querySelectorAll: (sel) => {
        const all = [];
        const walk = (n) => n.kids.forEach((k) => { all.push(k); walk(k); });
        walk(el);
        return sel === '*' ? all : all.filter((k) => k.hasAttribute('data-noscroll'));
      }};
    return el;
  };
  const win = {getComputedStyle: (el) => ({overflowY: el.oy})};
  it('the list ids come from the config only', () => {
    expect(isListCard('heat', {listCards: {ids: ['heat']}})).toBe(true);
    expect(isListCard('heat', {listCards: {ids: []}})).toBe(false);
    expect(isListCard('heat', {})).toBe(false);
    expect(Array.isArray(LAYOUT.listCards.ids)).toBe(true);
  });
  it('a collapsed card: a scrolling box inside is marked (ui.css clips it) and the card says it cuts content', () => {
    const inner = box(300, 100, 'auto');
    const card = box(200, 200, 'hidden', [box(200, 200, 'hidden', [inner], {'data-card-body': ''})]);
    expect(clipCard(card, false, win)).toBe(true);
    expect(card.getAttribute('data-scroll')).toBe('clip');
    expect(inner.hasAttribute('data-noscroll')).toBe(true);
  });
  it('the card body cut by its slot means "Show details"; a one-line ellipsis box does not', () => {
    const cut = box(200, 200, 'hidden', [box(260, 180, 'hidden', [], {'data-card-body': ''})]);
    expect(clipCard(cut, false, win)).toBe(true);
    const fits = box(200, 200, 'hidden', [box(180, 180, 'hidden', [box(20, 16, 'hidden')], {'data-card-body': ''})]);
    expect(clipCard(fits, false, win)).toBe(false);
  });
  it('a list card (or a Desk card opened in place) keeps its scroll: the marks are removed', () => {
    const inner = box(300, 100, 'auto');
    const card = box(200, 200, 'hidden', [inner]);
    clipCard(card, false, win);
    expect(clipCard(card, true, win)).toBe(false);
    expect(card.getAttribute('data-scroll')).toBe('list');
    expect(inner.hasAttribute('data-noscroll')).toBe(false);
  });
  it('the one card grid (CardGrid: every page and the React Desk) applies it', () => {
    for (const rel of ['../../components/ui/CardGrid.tsx']) {
      const src = readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
      expect(src, rel).toMatch(/card-scroll\.js/);
      expect(src, rel).toMatch(/clipCard\(/);
      expect(src, rel).toMatch(/isListCard\(/);
    }
    // the shared stylesheet holds the rule; a card body no longer scrolls by default
    const css = readFileSync(join(CORE, 'ui.css'), 'utf8');
    expect(css).toMatch(/\[data-scroll="clip"\] \[data-noscroll\] \{ overflow-y: hidden !important; \}/);
    expect(css).toMatch(/\.ui-card-body \{[^}]*overflow: hidden;/);
  });
});
