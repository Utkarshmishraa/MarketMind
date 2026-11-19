// T-3663 (owner 16 Nov 2026 UI sweep): "large gaps under the Research summary card; cards on Research are too long or too
// wide; the Paper page has the same gap problem ... the System page is the reference". Root cause: System's cards are all
// one column wide, so the one card flow (breakpoint placeCards) leaves no hole; Research › Results asked for 2- and
// 3-column cards and widened them further with `fill` (full-width rows), and a wide card sat under the LOWEST of its
// columns, leaving the short Summary column empty above it. Now one packing rule (layout.json grid) for every grid: no
// card spans the whole width of a multi-column grid, a wide card never leaves more than holeMax empty under a column
// (else it is one column wide), `fill` is retired, and a long card body scrolls inside the card (not on a phone).
// Fails on the old code: LAYOUT.grid, spanLimit and the --card-body-max token did not exist, placeCards drew the
// Results' Winning now card across all three columns over a 400 px hole, and three pages passed `fill`.
// Owner 16 Nov 2026 follow-ups: 3 columns per screen, 4 at most where cards hold less detail (grid.cols, phone 1, not the
// Option chain); no text or number on a card face is cut, clipped or ellipsised (11 rules truncated on the old code).
// Behaviour only: mocked heights, no pixels.
import fs from 'node:fs';
import path from 'node:path';
import {describe, expect, it} from 'vitest';
import {LAYOUT} from '../lib/ui-layout.js';
import {fluidCols, gridColsFor, pageColsCap, placeCards, spanLimit} from '../lib/ui-core/breakpoint';

const WEB = path.join(__dirname, '..');
const read = rel => fs.readFileSync(path.join(WEB, rel), 'utf8');
const GAP = LAYOUT.gap;
const RULES = LAYOUT.grid;

/** Replays the placement: each card's empty px under its columns (the hole it leaves above itself), and the spans. */
function packing(heights, wants, cols) {
  const {places} = placeCards(heights, wants, cols, GAP, RULES);
  const ends = new Array(cols).fill(0);
  const holes = places.map((p, i) => {
    const hole = p.top - Math.min(...ends);   // how far the card starts below the column that ends highest
    for (let k = p.col; k < p.col + p.w; k += 1) ends[k] = p.top + heights[i] + GAP;
    return hole;
  });
  return {places, holes};
}

function rand(seed) {
  let s = seed;
  return () => { s = (s * 16807) % 2147483647; return s / 2147483647; };
}

describe('T-3663 one packing rule for every page (System is the reference)', () => {
  it('the rule is layout config: a span cap per column count and a hole limit', () => {
    expect(RULES).toBeTruthy();
    for (const cols of [1, 2, 3, 4]) expect(spanLimit(cols, RULES)).toBeLessThan(Math.max(2, cols));
    expect(RULES.holeMax).toBeGreaterThan(0);
  });

  it('no card spans past the grid or across the whole width of a multi-column grid; no hole beyond holeMax', () => {
    const r = rand(11);
    for (const cols of [1, 2, 3, 4]) {
      for (let run = 0; run < 60; run += 1) {
        const n = 2 + Math.floor(r() * 10);
        const heights = Array.from({length: n}, () => 40 + Math.round(r() * 600));
        const wants = heights.map(() => 1 + Math.floor(r() * 5));
        const {places, holes} = packing(heights, wants, cols);
        places.forEach((p, i) => {
          expect(p.col + p.w, `${cols} cols card ${i}`).toBeLessThanOrEqual(cols);
          if (cols > 1) expect(p.w, `${cols} cols card ${i} full width`).toBeLessThan(cols);
          if (p.w > 1) expect(holes[i], `${cols} cols card ${i} hole`).toBeLessThanOrEqual(RULES.holeMax);
        });
      }
    }
  });

  it('Research › Results at 1366 (3 columns): nothing sits over a hole under the short Summary', () => {
    // Summary (1), My strategies (2), Winning now (3), Rules by kind (2), The day (1), Idea types (3), Research rules (2)
    const heights = [140, 560, 420, 380, 160, 700, 300];
    const wants = [1, 2, 3, 2, 1, 3, 2];
    const {places, holes} = packing(heights, wants, 3);
    expect(places.every(p => p.w < 3)).toBe(true);
    places.forEach((p, i) => { if (p.w > 1) expect(holes[i]).toBeLessThanOrEqual(RULES.holeMax); });
    expect(places[2]).toMatchObject({col: 0, top: 140 + GAP, w: 1});   // Winning now fills the Summary's column
  });

  it('Research › Paper (3 columns): the two-column cards never leave the one-column card\'s column empty', () => {
    // Today (2), Open now (1), Scorecard (2), Scores by idea type (2), Sessions (1), Performance (2)
    const heights = [520, 120, 300, 640, 200, 360];
    const wants = [2, 1, 2, 2, 1, 2];
    const {places, holes} = packing(heights, wants, 3);
    places.forEach((p, i) => { if (p.w > 1) expect(holes[i]).toBeLessThanOrEqual(RULES.holeMax); });
  });

  it('a page beside a list (2 columns: Trades, Ideas) and a phone draw one-column cards', () => {
    expect(packing([300, 100, 200], [2, 2, 1], 2).places.map(p => p.w)).toEqual([1, 1, 1]);
    expect(packing([300, 100], [2, 3], 1).places.map(p => [p.col, p.w])).toEqual([[0, 1], [0, 1]]);
  });

  it('every grid uses the rule and no page widens its cards with the retired `fill`', () => {
    const grid = read('components/ui/CardGrid.tsx');
    expect(grid).toMatch(/placeCards\(heights, els\.map\(wantOf\), cols, gap, LAYOUT\.grid\)/);
    expect(grid).not.toMatch(/fillRows/);
    expect(read('lib/ui-core/breakpoint.ts')).not.toMatch(/export function fillRows/);
    const pages = ['components/ai/news/NewsBoard.tsx', 'components/backtesting/ResultsTab.jsx', 'components/trades/strategies/StrategiesView.jsx'];
    for (const f of pages) expect(read(f), f).not.toMatch(/<PageLayout[^>]*\bfill\b(?!=)/);
    expect(read('components/ui/PageLayout.tsx')).not.toMatch(/\bfill\b/);
    expect(fs.existsSync(path.join(WEB, 'components/ui/PageGrid.tsx'))).toBe(false);   // the second, unused grid is gone
  });

  it('a card marked scroll keeps its long body inside the card outside the phone', () => {
    const tokens = read('app/ui-tokens.css');
    const phoneAt = tokens.indexOf('@media (max-width: ' + LAYOUT.bp.phone.maxWidth);
    expect(phoneAt).toBeGreaterThan(0);
    expect(tokens.slice(0, phoneAt)).toContain(`--card-body-max: ${RULES.bodyMaxVh}vh;`);
    expect(tokens.slice(phoneAt)).toContain('--card-body-max: none;');
    // UI refinement X3: only a card marked scroll (an unbounded list) keeps the inner scroll; the rest grow
    expect(read('lib/ui-core/ui.css')).toMatch(/\.ui-grid > \.ui-card\[data-scroll\] > \.ui-card-body \{[^}]*max-height: var\(--card-body-max[^}]*overflow: auto/);
  });

  it('every page, the Option chain too, uses the grid; a fullRow item is drawn outside it (t3663-full-rows)', () => {
    expect(RULES.ownLayout).toBeUndefined();
    expect(RULES.fullRow).toEqual(expect.arrayContaining(['positions-chart', 'option-chart', 'heat']));
    const grid = read('components/ui/CardGrid.tsx');
    expect(grid).not.toMatch(/'full'|ownLayout|packsOwn/);
  });
  it('3 columns per screen, 4 at most on a page of light cards, 1 on a phone (owner 16 Nov)', () => {
    // T-4030: the columns come from the grid's own width (the page less its padding), capped by the page
    const cols = (label, w) => gridColsFor(fluidCols(w - 2 * LAYOUT.pad, RULES.colMinW, LAYOUT.gap), label, RULES);
    for (const w of [1366, 1600, 1920, 2560]) {
      expect(cols('Research \u00b7 Results: cards', w)).toBe(3);
      expect(cols('Research \u00b7 Paper: cards', w)).toBeLessThanOrEqual(3);
      expect(cols('News \u00b7 India: cards', w)).toBeLessThanOrEqual(4);
    }
    expect(cols('Home: cards', 1920)).toBe(4);
    expect(cols('Trades \u00b7 Open: cards', 390)).toBe(1);
    expect(cols('Option chain \u00b7 NIFTY: cards', 1920)).toBe(3);   // owner 16 Nov: the Option chain too
    expect(read('components/ui/CardGrid.tsx')).toMatch(/gridColsFor\(fluidCols\(fit\.w, LAYOUT\.grid\.colMinW, fit\.gap\), label, LAYOUT\.grid\)/);   // X2: pageColsCap inside gridColsFor
  });

  // owner 16 Nov 2026: no text or number on a card face is cut off, clipped or hidden behind an ellipsis
  const walk = dir => fs.readdirSync(path.join(WEB, dir), {withFileTypes: true}).flatMap(e => (e.isDirectory()
    ? walk(`${dir}/${e.name}`) : e.name.endsWith('.module.css') ? [`${dir}/${e.name}`] : []));
  // not card faces: the header and strip, the alert box, the Charts page (no card grid), the Option chain's big tables
  // (MarketInsight, scroll boxes); the Option chain's card faces (InsightScreen) are checked like every other page
  const NOT_CARDS = /^components\/((shell|alerts-global|chart)\/|market-insight\/(?!InsightScreen\.module\.css))/;
  const rules = css => [...css.replace(/\/\*[\s\S]*?\*\//g, '').matchAll(/([^{}]+)\{([^{}]*)\}/g)].map(m => ({sel: m[1].trim(), body: m[2]}));

  it('no card-face rule truncates text (ellipsis, line clamp)', () => {
    const files = walk('components').filter(f => !NOT_CARDS.test(f));
    expect(files.length).toBeGreaterThan(20);
    const cut = [];
    for (const f of files) for (const r of rules(read(f))) if (/text-overflow:\s*ellipsis|line-clamp/.test(r.body)) cut.push(`${f} ${r.sel}`);
    for (const r of rules(read('lib/ui-core/ui.css'))) if (/\.ui-card|\.ui-state/.test(r.sel) && /text-overflow:\s*ellipsis|line-clamp/.test(r.body)) cut.push(`ui.css ${r.sel}`);
    expect(cut).toEqual([]);
  });

  it('the card has no fixed height that hides content (a tall body scrolls, never clips)', () => {
    for (const r of rules(read('lib/ui-core/ui.css')).filter(x => /\.ui-card(-body)?\b(?![-\w])/.test(x.sel))) {
      expect(r.body, r.sel).not.toMatch(/(^|[;\s])height:\s*\d/);
      expect(r.body, r.sel).not.toMatch(/overflow(-y)?:\s*(hidden|clip)/);
      if (/max-height/.test(r.body)) expect(r.body, r.sel).toMatch(/overflow:\s*auto/);
    }
  });

  // owner 16 Nov 2026 (some pages polished, others dull): every card face takes its text sizes from the one type scale
  // System uses (--f12 / --f14 / --f16 / --f20, ui-tokens.css); 138 literal px sizes on 13 stylesheets on the old code
  it('card-face stylesheets use the shared type scale, never a literal px font size', () => {
    const OTHERS = /^components\/((shell|alerts-global|chart|development|system\/accounts)\/|market-insight\/(?!InsightScreen\.module\.css))|DevelopmentBoard/;
    const files = walk('components').filter(x => !OTHERS.test(x));
    expect(files).toContain('components/market-insight/InsightScreen.module.css');
    const literal = [];
    for (const f of files) {
      for (const r of rules(read(f))) if (/font-size:\s*\d+px|font:[^;]*\s\d+px\//.test(r.body)) literal.push(`${f} ${r.sel}`);
    }
    expect(literal).toEqual([]);
  });

  // owner 16 Nov 2026: the Option chain card faces wrap and size to their content like every other page (old code: px
  // sizes of its own, fixed 16/26/16 px fact rows, 20 px signal rows, nowrap pills, chips, values and table cells)
  it('Option chain card faces: shared type scale, no fixed text rows, no nowrap clamp; sticky head and scroll boxes kept', () => {
    const css = read('components/market-insight/InsightScreen.module.css');
    expect(css).not.toMatch(/--fs-(meta|body|title|value)/);
    const all = rules(css);
    const byName = Object.fromEntries(all.map(r => [r.sel, r.body]));
    expect(byName['.fact']).toMatch(/grid-template-rows: auto auto auto/);
    expect(byName['.cardSignals li']).not.toMatch(/(^|[;\s])(min-)?height:\s*\d/);
    const wrapped = ['.pill', '.fresh', '.factValue', '.toolBtn', '.ladderSwitching', '.ladderLegend', '.tbl th, .tbl td'];
    for (const r of all.filter(x => wrapped.includes(x.sel))) expect(r.body, r.sel).not.toMatch(/white-space:\s*nowrap/);
    expect(byName['.cardRows .glyphRow']).toBeUndefined();
    // the tables head stays in view on a wide screen (T-4003: on a phone it scrolls away, its own later rule)
    expect(all.filter(r => r.sel === '.tablesHead').map(r => r.body).join(' ')).toMatch(/position: sticky/);
    // owner 16 Nov 2026 (Option chain item 9): only the chain matrix keeps its bounded box; the other tables grow
    expect(byName['.tablesBody [data-chain-scroll]']).toMatch(/max-height: 70vh; overflow: auto/);
    expect(css).not.toMatch(/\[data-table-scroll\][^{]*\{[^}]*max-height/);
  });

  // owner 16 Nov 2026: every card opens with its details shown on every load; a fold is for the visit only, so no saved
  // "collapsed" state hides a card face on the next load (old code: useFoldMap read the viewer's saved folds)
  it('cards render expanded by default and no saved fold is read on load', () => {
    expect(RULES.openOnLoad).toBe(true);
    const grid = read('components/ui/CardGrid.tsx');
    expect(grid).not.toMatch(/useFoldMap|readFold|useFold\(/);
    expect(grid).toMatch(/useState<Record<string, boolean>>\(\{\}\)/);
    expect(grid).toMatch(/open=\{folds\[c\.id\] \?\? LAYOUT\.grid\.openOnLoad\}/);
    expect(read('components/ui/use-viewer-prefs.ts')).not.toMatch(/export function useFoldMap/);
  });
});