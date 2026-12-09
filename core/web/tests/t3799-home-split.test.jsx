// T-3799 (owner 17 Nov 2026, live Home in session: "Biggest moves / Sectors: split these cards and use the space, show them
// more efficiently"). Behaviour on fixed data, not pixels: Rising and Falling side by side with the same number of rows,
// the sectors in two columns (rising strongest first, falling weakest first) with name, move, count and a small bar, every
// bar track at most a third of its row and no row wrapping, and the freed height used: the day chart carries the moves,
// the sectors carry the events, the map is the third column, and Events is drawn once. Fails on the old code: one stacked
// list each, a bar that took the whole free width, a diverging sector track, and the middle column twice the others.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, DashboardView, IndexBlock, indexBlockCards} from '../components/dashboard/Dashboard.jsx';
import {MoversBody, SectorBars, sectorSides} from '../components/dashboard/parts.jsx';
import {configContext} from './support/config-context.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const css = read('../components/dashboard/Dashboard.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = sel => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.[\]()'=]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';
const noop = () => {};
const count = (html, re) => (html.match(re) || []).length;
const row = (symbol, move, sector = 'IT') => ({symbol, move, sector});
const D = '2026-10-08';
const at = hms => Date.parse(`${D}T${hms}+05:30`);
const item = (symbol, pct, sector) => ({symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID',
  quoteTimestamp: `${D}T11:00:00+05:30`});
const SECTORS = [{name: 'Consumer Durables', avg: 1.36, count: 2}, {name: 'Financial Services', avg: 0.78, count: 12},
  {name: 'Fast Moving Consumer Goods', avg: 0.01, count: 4}, {name: 'Information Technology', avg: -0.25, count: 4},
  {name: 'Oil Gas & Consumable Fuels', avg: -0.86, count: 3}, {name: 'Power', avg: -1.1, count: 2}];

describe('Biggest moves: Rising and Falling side by side', () => {
  const lists = {rising: [row('A', 3), row('B', 2), row('C', 1.5), row('D', 1), row('E', 0.5), row('F', 0.2)], falling: [row('X', -2), row('Y', -0.4)]};
  const html = renderToStaticMarkup(<MoversBody lists={lists} basis="prev" onBasis={noop} onOpen={noop} />);
  it('two columns in one card, the same number of rows each, the basis switch kept', () => {
    expect(html).toMatch(/data-testid="movers-bars"/);
    const up = html.slice(html.indexOf('data-testid="movers-up"'), html.indexOf('data-testid="movers-down"'));
    const down = html.slice(html.indexOf('data-testid="movers-down"'));
    expect(count(up, /<li/g)).toBe(6);
    expect(count(down, /<li/g)).toBe(6);                 // 2 movers and 4 empty rows, so the columns line up
    expect(count(down, /data-pad=""/g)).toBe(4);
    expect(html).toContain('vs previous close');
    expect(html).toContain('vs open');
  });
  it('a row is the name, the move, then a bar whose track is at most a third of the row; rows never wrap', () => {
    expect(up(html)).toMatch(/>A<\/button><span[^>]*>▲ \+3\.00%<\/span><span[^>]*data-viz/);
    expect(rule('.barList li')).toMatch(/grid-template-columns:\s*max-content max-content minmax\(0, 1fr\)/);   // owner 17 Nov: the name takes what it needs, the bar what is left
    expect(rule('.barList li > button')).not.toMatch(/ellipsis|overflow:\s*hidden/);   // owner 16 Nov: a name is never cut off
    expect(rule('.sideCols > div')).toMatch(/min-width:\s*min-content/);   // a column never narrower than its rows: the pair stacks instead
    expect(rule('.barList li')).toMatch(/white-space:\s*nowrap/);
    expect(rule('.sideCols')).toMatch(/flex-wrap:\s*wrap/);
    expect(rule('.sideCols > div')).toMatch(/flex:\s*1 1 140px/);   // two columns fit a 375 px phone card, else they stack
  });
});
function up(html) { return html.slice(html.indexOf('data-testid="movers-up"'), html.indexOf('data-testid="movers-down"')); }

describe('Sectors: two columns, the leader and the weakest at the top', () => {
  it('rising strongest first, falling weakest first; name, move, count and a small bar per row', () => {
    const {up: u, down: d} = sectorSides(SECTORS);
    expect(u.map(s => s.name)).toEqual(['Consumer Durables', 'Financial Services', 'Fast Moving Consumer Goods']);
    expect(d.map(s => s.name)).toEqual(['Power', 'Oil Gas & Consumable Fuels', 'Information Technology']);
    const html = renderToStaticMarkup(<SectorBars sectors={SECTORS} />);
    expect(html).toMatch(/data-testid="sectors-up"/);
    expect(html).toMatch(/data-testid="sectors-down"/);
    expect(html).toMatch(/Rising \(<!-- -->3<!-- -->\)|Rising \(3\)/);
    const first = html.slice(html.indexOf('data-testid="sectors-down"'));
    expect(first).toMatch(/^[^]*?<li[^>]*><span[^>]*>Power<\/span><span[^>]*>▼ −1\.10%<\/span><small[^>]*>2<\/small><span[^>]*data-viz/);
    expect(rule('.sectorBars li')).toMatch(/grid-template-columns:\s*minmax\(min-content, \d+fr\) max-content minmax\(3ch, max-content\) minmax\(12px, 1fr\)/);   // T-4144: the name is never under its longest word
    expect(rule('.sectorBars li')).toMatch(/white-space:\s*nowrap/);
    expect(css).not.toMatch(/divTrack/);   // the old diverging track (half the row each way) is gone
  });
});

describe('the freed height is used: three columns of about the same content, Events once', () => {
  it('the day chart carries the moves, the sectors carry the events, the map is the third column; no column stretches', () => {
    const config = configContext();
    const universe = {name: 'NIFTY 50', status: 'OK', error: '', items: [item('BEL', 2, 'Capital Goods'), item('LT', 1, 'Capital Goods'),
      item('INFY', -1, 'Information Technology'), item('TCS', -0.5, 'Information Technology')]};
    const ui = {index: 'NIFTY', selected: 'NSE:NIFTY 50', heatMode: 'sector', moversBasis: 'prev', research: ''};
    const view = buildView({config, now: at('11:00:00'), insight: {error: '', data: {indices: []}}, universe, catalogue: {rows: []},
      monitor: {data: {events: []}, error: ''}, plan: {data: {calendar: {events_today: []}}, error: ''}, news: {data: {items: []}, error: ''}, ui});
    const cards = indexBlockCards({view, ui, set: {heatMode: noop, moversBasis: noop, research: noop}, universe, now: at('11:00:00')});
    expect(cards.map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);
    const html = renderToStaticMarkup(<IndexBlock value="NIFTY" onChoose={noop} cards={cards} />);
    const cols = html.split(/class="[^"]*focusCol[^"]*"/).slice(1);
    expect(cols).toHaveLength(3);
    expect(cols[0]).toMatch(/data-card="index-today"[\s\S]*data-card="moves"/);
    expect(cols[1]).toMatch(/data-card="sectors"[\s\S]*data-card="events"/);
    expect(cols[2]).toMatch(/data-card="heat"/);
    expect(rule('.focusRow')).toMatch(/align-items:\s*stretch/);
    const page = renderToStaticMarkup(<DashboardView view={view} ui={ui} set={{heatMode: noop, moversBasis: noop, research: noop, index: noop}} universe={universe} now={at('11:00:00')} />);
    expect(count(page, /data-card="events"/g)).toBeLessThanOrEqual(1);
  });
});

describe('Sectors: a sector at exactly 0.00% is not "Rising"', () => {
  it('goes to a short Unchanged line, never into either column (live 9 Dec 2026: Midcap Technology 0.00% under Rising)', () => {
    const rows = [{name: 'Financial Services', avg: 0.83, count: 9}, {name: 'Information Technology', avg: 0, count: 1}, {name: 'Autos', avg: -3.26, count: 2}];
    const {up: u, down: d, flat} = sectorSides(rows);
    expect(u.map(s => s.name)).toEqual(['Financial Services']);
    expect(d.map(s => s.name)).toEqual(['Autos']);
    expect(flat.map(s => s.name)).toEqual(['Information Technology']);
    const html = renderToStaticMarkup(<SectorBars sectors={rows} />);
    expect(html).toMatch(/Rising \(<!-- -->1<!-- -->\)|Rising \(1\)/);
    expect(html).toMatch(/Unchanged: (<!-- -->)?Technology/);
  });
});
