// T-3901 (owner 17 Nov 2026, live, Home with Midcap NIFTY chosen: "midcap today on home is using full width to show card,
// check others as well"): under every index chip Home keeps the one layout rule (3 columns per screen, 4 at most, no
// card wider than one column unless the rule's spanMax lets it, no second full-width "companies" card), and the KPI tiles
// say whose number they show. Behaviour on SIMULATED rows with a fixed clock; column counts come from layout.json, never
// pixels. Fails on the old code: an index with no company list returned [today, a 'heat' note card] drawn as two
// full-width rows; the block was flex columns of 1 1 300px (three wide columns at 1920 over a four-column grid);
// "Stocks up / down" said NIFTY 50's count with no name under Midcap NIFTY or Bank NIFTY; "Sectors up" said "needs
// company quotes" for an index with no list; a long sector name ran over its neighbour (T-3882); the sector count was
// printed against the move ('+1.26%98', T-3882).
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, DashboardView, IndexBlock, homeBlockColumns, indexBlockCards} from '../components/dashboard/Dashboard.jsx';
import {indexBreadth} from '../components/dashboard/model.js';
import {dashboardKpis} from '../components/dashboard/template.js';
import {heatProvider} from '../components/dashboard/home-index.js';
import {watchlistCards} from '../components/dashboard/pickCards.jsx';
import {INDEX_LIST, INDEX_ROOTS} from '../lib/indices.js';
import {LAYOUT} from '../lib/ui-layout.js';
import {spanLimit} from '../lib/ui-core/breakpoint.js';
import {configContext} from './support/config-context.js';

const D = '2026-10-08';
const NOW = Date.parse(`${D}T11:42:07+05:30`);
const config = configContext();
const noop = () => {};
const set = {index: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/\s+/g, ' ');
const item = (symbol, pct, sector) => ({symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID',
  quoteTimestamp: `${D}T11:41:00+05:30`});
const row = (symbol, last) => ({symbol, name: symbol, last, change: 10, percent_change: 0.4, open: last - 5, high: last + 20, low: last - 30,
  previous_close: last - 10, timestamp: `${D}T11:42:07+05:30`});
const insight = {error: '', data: {orchestrator: {status: 'VALID', observed_at: `${D}T11:42:07+05:30`},
  indices: INDEX_ROOTS.map((s, i) => row(s, 1000 + i * 100)), breadth: {advances: 36, declines: 14, ratio: 2.57, constituents_quoted: 50}}};
// the lists the live catalogue has (17 Nov 2026): NSE's niftyindices files only; the rest have none
const LISTED = new Set(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'NIFTYNXT50']);
const catalogue = {rows: [{provider_symbol: heatProvider('ALL'), has_members: true},
  ...INDEX_LIST.map(i => ({provider_symbol: heatProvider(i.symbol), has_members: LISTED.has(i.symbol)}))]};
const universeFor = index => {
  const name = heatProvider(index).replace(/^NSE:/, '');
  if (!LISTED.has(index) && index !== 'ALL') return {name, status: 'UNSUPPORTED', error: 'No verified company list for this index yet.', items: []};
  const oneSector = index === 'BANKNIFTY' || index === 'FINNIFTY';
  return {name, status: 'OK', error: '', items: [item('AAA', 1.2, 'Financial Services'), item('BBB', -0.4, oneSector ? 'Financial Services' : 'Information Technology'),
    item('CCC', 0.3, oneSector ? 'Financial Services' : 'Capital Goods'), {...item('DDD', null, 'Financial Services'), quoteStatus: 'MISSING'}]};
};
const viewOf = index => {
  const universe = universeFor(index);
  const ui = {index, selected: heatProvider(index), heatMode: 'sector', moversBasis: 'prev', research: ''};
  const view = buildView({config, now: NOW, insight, universe, catalogue, monitor: {data: {events: []}, error: ''},
    plan: {data: {calendar: {events_today: []}}, error: ''}, news: {data: {items: []}, error: ''}, ui});
  return {ui, view, universe};
};
const CHIPS = ['ALL', ...INDEX_ROOTS];
const columnCounts = () => [...new Set([1, 2, LAYOUT.grid.cols.default, LAYOUT.grid.cols.light])];

describe('every chip keeps the layout rule (layout.json grid)', () => {
  for (const index of CHIPS) {
    it(`${index}: no block card wider than the rule allows, no second card for a missing company list`, () => {
      const {ui, view, universe} = viewOf(index);
      const cards = indexBlockCards({view, ui, set, universe, now: NOW});
      const listed = index === 'ALL' || LISTED.has(index);
      if (!listed) {
        // the day card alone, the missing list said once inside it, drawn by the page grid (one column)
        expect(cards.map(c => c.id)).toEqual(['index-today']);
        expect(cards[0].grid).toBe(true);
        const body = renderToStaticMarkup(<>{cards[0].body}</>);
        expect(body.match(/data-testid="heat-no-members"/g)).toHaveLength(1);
        expect(text(body)).toMatch(new RegExp(`No company list recorded for ${INDEX_LIST.find(i => i.symbol === index).label} yet`));
        for (const n of columnCounts()) expect(homeBlockColumns(cards.filter(c => !c.grid).map(c => c.id), n)).toEqual([]);
        const page = renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={universe} now={NOW} />);
        expect(page).not.toMatch(/companies<\/h3>/);
        expect(page.match(/data-card="index-today"/g)).toHaveLength(1);
        expect(page).not.toMatch(/focusCol/);
        // it leads the grid's cards, so it sits first, one column wide beside them
        expect(page.indexOf('data-card="index-today"')).toBeLessThan(page.indexOf('data-card="every-index"'));
        expect(page).not.toMatch(/data-card="index-today"[^>]*data-cols="[2-9]"/);
        return;
      }
      expect(cards.map(c => c.id)).toContain('heat');
      const ids = cards.map(c => c.id);
      for (const n of columnCounts()) {
        const cols = homeBlockColumns(ids, n);
        const spans = cols.reduce((s, c) => s + c.span, 0);
        expect(spans, `${n} columns`).toBeLessThanOrEqual(n);
        expect(cols.flatMap(c => c.ids).sort(), `${n} columns`).toEqual([...ids].sort());   // every card drawn once
        for (const c of cols) {
          const max = c.ids.includes('heat') ? spanLimit(n, LAYOUT.grid) : 1;
          expect(c.span, `${n}: ${c.ids}`).toBeLessThanOrEqual(max);
        }
        // the grid's whole width is used once the map is there (no empty column beside it)
        if (n > 1) expect(spans, `${n} columns used`).toBe(Math.min(n, cols.filter(c => !c.ids.includes('heat')).length + spanLimit(n, LAYOUT.grid)));
      }
    });
  }
  it('the block draws the grid\'s column count it is given, from the config before the width is known', () => {
    const {ui, view, universe} = viewOf('NIFTY');
    const cards = indexBlockCards({view, ui, set, universe, now: NOW});
    const at = cols => renderToStaticMarkup(<IndexBlock value="NIFTY" onChoose={noop} cards={cards} cols={cols} />);
    expect(at(null)).toContain(`data-cols="${LAYOUT.grid.cols.default}"`);
    expect(at(LAYOUT.grid.cols.light)).toContain(`data-cols="${LAYOUT.grid.cols.light}"`);
    expect(at(LAYOUT.grid.cols.light)).toMatch(new RegExp(`data-span="${spanLimit(LAYOUT.grid.cols.light, LAYOUT.grid)}" data-col="map"`));
    // four grid columns: the map takes the spanMax the rule allows, the rest one column each
    const four = homeBlockColumns(cards.map(c => c.id), LAYOUT.grid.cols.light);
    expect(four.find(c => c.ids.includes('heat')).span).toBe(spanLimit(LAYOUT.grid.cols.light, LAYOUT.grid));
    expect(at(1).match(/focusCol/g)).toHaveLength(1);   // a phone: one column, every card in the phone order
  });
  it('a one-sector index leaves no near-empty middle column: the moves join the events', () => {
    const {ui, view, universe} = viewOf('BANKNIFTY');
    const ids = indexBlockCards({view, ui, set, universe, now: NOW}).map(c => c.id);
    expect(ids).not.toContain('sectors');
    expect(homeBlockColumns(ids, 3).map(c => c.ids)).toEqual([['index-today'], ['moves', 'events'], ['heat']]);
  });
});

describe('a card with one line is one column wide', () => {
  it('the next session\'s list with no list yet is one column; with picks it may take two', () => {
    const empty = watchlistCards({plan: {}, readFailures: {}, sectorOf: () => ''}, noop)
      .find(c => c.id === 'provisional');
    expect(empty.w).toBe(1);
    expect(renderToStaticMarkup(<>{empty.body}</>)).toContain('data-testid="provisional-empty"');
  });
});

describe('the KPI tiles say whose number they show', () => {
  const kpi = (index, id) => dashboardKpis(viewOf(index).view).find(k => k.id === id);
  it('an index with its own list counts its own companies, named', () => {
    const k = kpi('BANKNIFTY', 'stocks');
    expect(k.value).toBe('2 / 1');
    expect(k.change).toMatch(/^Bank NIFTY · /);
    expect(k.source).toMatch(/^Bank NIFTY companies/);
    expect(indexBreadth(universeFor('BANKNIFTY').items)).toMatchObject({advances: 2, declines: 1, unchanged: 0, quoted: 4, rest: 1});
  });
  it('an index with no list shows NIFTY 50\'s count, said so; its sectors tile names the missing list', () => {
    const k = kpi('MIDCPNIFTY', 'stocks');
    expect(k.value).toBe('36 / 14');
    expect(k.change).toMatch(/^NIFTY 50 · /);
    expect(kpi('MIDCPNIFTY', 'sectors').reason).toBe('Midcap NIFTY has no company list recorded');
    expect(kpi('SENSEX50', 'sectors').reason).toBe('SENSEX 50 has no company list recorded');
  });
  it('NIFTY 50 and All read the feed\'s NIFTY 50 count; the sectors leader names its list', () => {
    expect(kpi('NIFTY', 'stocks').change).toMatch(/^NIFTY 50 · /);
    expect(kpi('ALL', 'stocks').change).toMatch(/^NIFTY 50 · /);
    expect(kpi('NIFTYNXT50', 'sectors').change).toMatch(/leads · NIFTY Next 50$/i);
  });
});

describe('the heatmap and sectors words stay inside their own boxes (T-3882)', () => {
  const css = readFileSync(fileURLToPath(new URL('../components/dashboard/Dashboard.module.css', import.meta.url)), 'utf8').replace(/\/\*[\s\S]*?\*\//g, '');
  const rule = sel => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.[\]()'=>]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';
  it('a long sector name shortens inside its block, its full name in the head\'s title', () => {
    expect(rule('.sectorHead')).toMatch(/flex-wrap:\s*nowrap/);
    expect(rule('.sectorHead > span')).toMatch(/white-space:\s*normal/);   // a long sector name wraps between its words inside its block
    expect(rule('.sectorHead > span')).not.toMatch(/ellipsis/);   // owner 16 Nov: nothing on a card face is cut off
    expect(rule('.sectorHead em')).toMatch(/flex:\s*none/);
  });
  it('the company count has its own cell apart from the move', () => {
    expect(rule('.sectorBars li')).toMatch(/max-content minmax\(3ch, max-content\)/);
    expect(rule('.sectorBars small')).toMatch(/padding-left:\s*var\(--sp\d\)/);
  });
});
