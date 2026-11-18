// T-1397: the shared layout core (core/web/lib/ui-core) used by the web app and the Desk. Behaviour checks; layout
// numbers come from the one config (core/web/lib/ui-layout.js, generated from core/config/ui/layout.json).
import {readFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '@/lib/ui-layout.js';
import {ageChip, quoteStaleLimit, coarseDuration} from '@/lib/ui-core/age.js';
import {kpiQty, kpiMoney, sentenceMoney, MINUS, NO_VALUE} from '@/lib/ui-core/money.js';
import {ageOf, durationText} from '@/lib/ui-core/age.js';
import {kpiState, changeTone} from '@/lib/ui-core/kpi-state';
import {breakpointFor, fluidCols} from '@/lib/ui-core/breakpoint.js';

const CORE = fileURLToPath(new URL('../../lib/ui-core/', import.meta.url));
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

  it('sentences use the rupee sign and the full amount (T-2383: never "Rs")', () => {
    expect(sentenceMoney(42264)).toBe('₹42,264');
    expect(sentenceMoney(-625)).toBe(`${MINUS}₹625`);
    expect(sentenceMoney(750, {sign: true})).toBe('+₹750');
    expect(sentenceMoney(1243000)).toBe('₹12,43,000');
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
  it('maps screen widths to breakpoints (the side menu and alert box widths)', () => {
    const {laptop, desktop, phone} = LAYOUT.viewports;
    expect(breakpointFor(laptop.w, LAYOUT)).toBe('1366');
    expect(breakpointFor(desktop.w, LAYOUT)).toBe('1920');
    expect(breakpointFor(1700, LAYOUT)).toBe('1600');
    expect(breakpointFor(phone.w, LAYOUT)).toBe('phone');
    expect(breakpointFor(1024, LAYOUT)).toBe('1366');
  });

  it('T-4030 / T-1643: the columns come from the grid width: one per minimum column width, never a narrower card', () => {
    const m = LAYOUT.grid.colMinW, g = LAYOUT.gap;
    expect(fluidCols(2 * m + g, m, g)).toBe(2);        // exactly two minimum columns
    expect(fluidCols(2 * m + g - 1, m, g)).toBe(1);    // a pixel short: one
    expect(fluidCols(100, m, g)).toBe(1);              // never fewer than one
    expect(fluidCols(0, m, g)).toBe(null);             // width not known yet: the CSS flow draws
  });

  it('the layout config is read-only at runtime', () => {
    expect(Object.isFrozen(LAYOUT) && Object.isFrozen(LAYOUT.grid.cols)).toBe(true);
  });
});

describe('the core is self-contained: plain ES modules, a sibling core file its only import', () => {
  it('has no imports (but a sibling core file), no DOM, no network and no bundler-only syntax', () => {
    // T-4123 part 2: the files plain Node also loads stay JavaScript (age, intl-cache, money, plain-words: the CommonJS
    // desk logic requires them) and a sibling JavaScript file is imported by its .js name; the rest are strict
    // TypeScript, imported by the bare sibling name (no suffix, as the bundler and Vitest resolve it)
    const files = readdirSync(CORE).filter(f => /\.(js|ts)$/.test(f));
    // T-1473: + the shared plain words; T-1513: + the no-inner-scroll rule; T-1512: + the card-detail formatter (it imports
    // its sibling plain-words.js)
    // T-1528: + the NIFTY plan words (it imports its sibling age.js); T-1405 c: + the memo comparators' one equality
    // T-2115: - layout-cards.js and card-scroll.js (retired); T-2114: + viewer-prefs.js (folds and card order; storage passed in)
    // owner 16 Nov 2026: + inner-scroll.js (the one inner-scroll rule of the one-design guard)
    // T-1928: + intl-cache.js (the one kept-formatter cache); T-1098: + empty-words.js (the one empty/waiting wording)
    // T-2603: + size.js (the one size format: storage stores and service memory; imports its sibling money.js)
    // T-2642 Part 8: + provenance.js (the one provenance vocabulary, no import)
    // T-2875: + urgency-words.js (the one urgency levels and words, no import: the card grid says them)
    // T-3290: + page-help.js (the page's one help store: card and control lines for About this page, no import)
    expect(files.sort()).toEqual(['age.js', 'backtest-status.ts', 'breakpoint.js', 'empty-words.ts', 'fact-format.js', 'inner-scroll.ts', 'intl-cache.js', 'kpi-state.ts', 'money.js', 'nifty-plan.ts', 'page-frame.ts', 'page-help.ts', 'plain-words.js', 'provenance.js', 'rail.ts', 'same-data.ts', 'session-mode.ts', 'size.ts', 'urgency-words.ts', 'viewer-prefs.js']);
    const SIBLING = /^\s*import \{[^}]+\} from '\.\/([a-z-]+)(\.js)?';$/;
    for (const f of files) {
      const src = readFileSync(join(CORE, f), 'utf8');
      // the one import form: a sibling file of this folder by its relative path (.js for a JavaScript sibling, none for TS)
      for (const m of src.matchAll(/^\s*import\b.*$/gm)) {
        expect(m[0], f).toMatch(SIBLING);
        const [, name, js] = SIBLING.exec(m[0]);
        expect(files, `${f}: ${m[0]}`).toContain(`${name}.${js ? 'js' : 'ts'}`);
      }
      expect(src.replace(/^\s*import \{[^}]+\} from '\.\/[a-z-]+(\.js)?';$/gm, ''), f).not.toMatch(/^\s*import\b|require\(|\bdocument\.|\bwindow\.|\bfetch\(|localStorage|process\.env|@\//m);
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
    expect(ageChip({asOf: Date.parse('2026-10-23T15:30:00+05:30'), now: Date.parse('2026-10-23T18:00:00+05:30'), closed: true})).toMatchObject({chip: '', state: 'closed', exact: 'updated 15:30:00'});   // owner 5 Nov 02:06: the top bar says the time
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
// T-2115 (owner 28-29 Oct): the fixed 4-row grid that stretched every card to its cells (layout-cards.js) and the
// no-inner-scroll clip it needed (card-scroll.js) are retired: a card is as tall as its content (a masonry of 1 px rows).
describe('the card grid: cards as tall as their content (T-2115)', () => {
  it('the grid has no fixed rows and never stretches a card; the retired packing files are gone', () => {
    const css = readFileSync(join(CORE, 'ui.css'), 'utf8');
    const grid = css.match(/\.ui-grid \{[^}]*\}/)[0];
    expect(grid).toMatch(/grid-auto-rows: 1px/);
    expect(grid).toMatch(/align-items: start/);
    expect(grid).not.toMatch(/grid-template-rows/);
    const card = css.match(/\.ui-card \{[^}]*\}/)[0];
    expect(card).toMatch(/align-self: start/);
    expect(card).not.toMatch(/height: 100%|flex: 1/);
    expect(css.match(/\.ui-card-body \{[^}]*\}/)[0]).not.toMatch(/flex: 1|overflow: hidden/);
    expect(LAYOUT.rows).toBeUndefined();
    expect(LAYOUT.maxCards).toBeUndefined();
    const src = readFileSync(fileURLToPath(new URL('../../components/ui/CardGrid.tsx', import.meta.url)), 'utf8');
    expect(src).toMatch(/el\.style\.gridRow = row/);   // T-2507 L: pinned by placeCards (its first row + its height)
    expect(src).toMatch(/placeCards\(/);
    expect(src).not.toMatch(/layout-cards|card-scroll/);
  });
});
