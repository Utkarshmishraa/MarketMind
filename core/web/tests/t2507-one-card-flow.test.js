// T-2507 L (owner 31 Oct 2026, screenshot of Options at ~1900 px): large empty holes. The ladder column ended after ~300 px,
// the tool column after one card, the third column ran on, and "Past ideas" / "Ask about this" sat in a row under the
// tallest column. Two causes: the browser's own grid placement (row-by-row scan, a two-column card waits for a row where
// both its columns are free and later cards never go back up), and the research page stacking a second card grid under
// the options grid. Now every grid places its cards with ONE flow (breakpoint placeCards: the next card goes to the column
// that ends highest) and no page renders a second grid under the first. Behaviour only: mocked heights, no pixels.
import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {placeCards} from '../lib/ui-core/breakpoint';

const WEB = path.join(__dirname, '..');
const GAP = 8;

/** Every column ends within one card (the tallest placed card plus the gap) of every other. */
function spread(heights, wants, cols) {
  const {ends} = placeCards(heights, wants, cols, GAP);
  return {ends, spread: Math.max(...ends) - Math.min(...ends), limit: Math.max(...heights) + GAP};
}

describe('one card flow: a short column takes the next card', () => {
  it('the owner\'s Options page (3 columns, a two-column change card): no column ends more than one card short', () => {
    // ladder, change (2 wide), signals, what this means, easy to trade?, find a contract, past ideas, ask about this
    const heights = [300, 200, 120, 80, 260, 180, 220, 90];
    const wants = [1, 2, 1, 1, 1, 1, 1, 1];
    const {spread: s, limit} = spread(heights, wants, 3);
    expect(s).toBeLessThanOrEqual(limit);
  });

  it('holds for any heights at 2, 3 and 4 columns (single-column cards)', () => {
    let seed = 7;
    const rand = () => { seed = (seed * 16807) % 2147483647; return seed / 2147483647; };
    for (const cols of [2, 3, 4]) {
      for (let run = 0; run < 50; run += 1) {
        const n = cols + Math.floor(rand() * 10);
        const heights = Array.from({length: n}, () => 40 + Math.round(rand() * 500));
        const {spread: s, limit} = spread(heights, heights.map(() => 1), cols);
        expect(s, `${cols} cols, heights ${heights.join(',')}`).toBeLessThanOrEqual(limit);
      }
    }
  });

  it('keeps the urgency order reading top to bottom, left to right, and is deterministic', () => {
    const heights = [100, 300, 150, 120, 90, 60];
    const {places} = placeCards(heights, [], 3, GAP);
    expect(places.slice(0, 3).map(p => [p.col, p.top])).toEqual([[0, 0], [1, 0], [2, 0]]);   // the first row, in order
    const tops = places.map(p => p.top);
    expect(tops).toEqual([...tops].sort((a, b) => a - b));   // a later card never sits above an earlier one
    expect(places[3]).toEqual({col: 0, top: 108, w: 1});      // the shortest column (the 100 px card's) takes card 4
    expect(placeCards(heights, [], 3, GAP)).toEqual(placeCards(heights, [], 3, GAP));
  });

  it('a wide card takes the run of columns that ends highest; the phone is one column in reading order', () => {
    const {places} = placeCards([100, 50, 300, 80], [1, 1, 1, 2], 3, GAP);
    expect(places[3]).toEqual({col: 0, top: 108, w: 2});   // columns 1-2 would start at 308 (under the 300 px card)
    const phone = placeCards([100, 300, 50], [1, 2, 1], 1, GAP).places;
    expect(phone.map(p => [p.col, p.top, p.w])).toEqual([[0, 0, 1], [0, 108, 1], [0, 416, 1]]);
  });

  it('the card grid pins every card where placeCards puts it (not the browser\'s row scan)', () => {
    const src = fs.readFileSync(path.join(WEB, 'components/ui/CardGrid.tsx'), 'utf8');
    expect(src).toMatch(/placeCards\(heights,/);
    expect(src).toMatch(/el\.style\.gridColumn = column/);
    expect(src).toMatch(/el\.style\.gridRow = row/);
  });
});

// ── no page renders two stacked card grids ─────────────────────────────────────────────────────────────────────────
const SOURCE = /\.(jsx?|tsx?)$/;
function walk(dir, out = []) {
  for (const name of fs.readdirSync(path.join(WEB, dir))) {
    const rel = `${dir}/${name}`;
    if (fs.statSync(path.join(WEB, rel)).isDirectory()) walk(rel, out);
    else if (SOURCE.test(name)) out.push(rel);
  }
  return out;
}
const FILES = ['components', 'app'].flatMap(d => walk(d)).filter(f => !f.startsWith('components/ui/'));
const read = rel => fs.readFileSync(path.join(WEB, rel), 'utf8').replace(/\/\*[\s\S]*?\*\//g, ' ').replace(/(^|[^:'"`\w])\/\/.*$/gm, '$1');

/** The end of the JSX element that starts at `start` (`<Name`): after its `/>`, or after its `</Name>`. */
function elementEnd(src, start, name) {
  let depth = 0, quote = '';
  for (let i = start + 1; i < src.length; i += 1) {
    const ch = src[i];
    if (quote) { if (ch === quote && src[i - 1] !== '\\') quote = ''; continue; }
    if (ch === '"' || ch === "'" || ch === '`') { if (depth > 0 || ch === '"') quote = ch; continue; }
    if (ch === '{') depth += 1;
    else if (ch === '}') depth -= 1;
    else if (depth === 0 && ch === '/' && src[i + 1] === '>') return i + 2;
    else if (depth === 0 && ch === '>') {
      const close = src.indexOf(`</${name}>`, i);
      return close < 0 ? i + 1 : close + name.length + 3;
    }
  }
  return src.length;
}

/** The card grids a file renders: <CardGrid>, <PageLayout cards=…>, and components of files that render one. */
function gridsIn(rel, gridNames) {
  const src = read(rel);
  const out = [];
  for (const m of src.matchAll(/<(CardGrid|PageLayout|[A-Z][\w$]*)\b/g)) {
    const name = m[1];
    const end = elementEnd(src, m.index, name);
    const own = src.slice(m.index, end);
    if (name === 'CardGrid' || (name === 'PageLayout' && /\bcards=\{/.test(own)) || gridNames.has(name)) out.push({name, start: m.index, end});
  }
  return {src, grids: out};
}

function importedNames(rel, gridFiles) {
  const src = read(rel);
  const names = new Set();
  const resolve = spec => {
    const base = spec.startsWith('@/') ? spec.slice(2) : spec.startsWith('.') ? path.posix.join(path.posix.dirname(rel), spec) : null;
    if (!base) return null;
    return ['', '.jsx', '.js', '.tsx', '.ts', '/index.ts', '/index.js'].map(e => base + e).find(f => gridFiles.has(f)) || null;
  };
  for (const m of src.matchAll(/import\s+([\w$]+)[^'"]*from\s+['"]([^'"]+)['"]/g)) if (resolve(m[2])) names.add(m[1]);
  for (const m of src.matchAll(/(?:const|let)\s+([\w$]+)\s*=\s*dynamic\(\s*\(\)\s*=>\s*import\(\s*['"]([^'"]+)['"]/g)) if (resolve(m[2])) names.add(m[1]);
  return names;
}

describe('no page renders two stacked card grids', () => {
  // a grid file: one that renders a card grid itself; a file that renders a grid file's component renders a grid too
  const gridFiles = new Set(FILES.filter(f => gridsIn(f, new Set()).grids.length));
  for (let changed = true; changed;) {
    changed = false;
    for (const f of FILES) if (!gridFiles.has(f) && gridsIn(f, importedNames(f, gridFiles)).grids.length) { gridFiles.add(f); changed = true; }
  }

  it('finds the grids (the check reads the pages it guards)', () => {
    for (const f of ['components/market-insight/InsightScreen.jsx', 'components/market-insight/ResearchPage.jsx', 'components/dashboard/Dashboard.jsx',
      'components/news/NewsBoard.tsx', 'components/trades/TradesPage.jsx', 'components/system/HealthView.jsx']) expect(gridFiles.has(f), f).toBe(true);
  });

  it('a file renders a second card grid only in another branch, never under the first', () => {
    const stacked = [];
    // owner 12 Dec 2026 ("put all the tabs in one page"): News (India, Drishti, Insights, World) and System (Health with the
    // logs, Settings with Kite and accounts) are one page of sections, each the board it was as a tab: a reasoned exception
    const BY_OWNER = new Set(['components/news/NewsOnePage.jsx', 'components/system/SystemViews.jsx', 'components/trades/BookView.jsx']);
    for (const f of gridFiles) {
      if (BY_OWNER.has(f)) continue;
      const {src, grids} = gridsIn(f, importedNames(f, gridFiles));
      for (let i = 1; i < grids.length; i += 1) {
        const between = src.slice(grids[i - 1].end, grids[i].start);
        // another branch: a ternary's else, another return, or another function
        if (!/\s:\s|\)\s*:|\breturn\b|=>|\bfunction\b/.test(between)) stacked.push(`${f}: <${grids[i - 1].name}> then <${grids[i].name}>`);
      }
    }
    expect(stacked).toEqual([]);
  });
});
