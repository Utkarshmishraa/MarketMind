// T-3799 (owner 17 Nov 2026, Home on NIFTY FIN SERVICE: "user has to select the index at top then scroll to the bottom to
// see the heatmap... total useless"; the one-sector heatmap was one narrow column of tiles in a wide empty card with a
// scroll bar; "only a few indices on Home show their line chart... add for all"). Behaviour, not pixels:
//  - the chosen index's cards (day chart, biggest moves, sectors, heatmap) sit with the switcher in one block BEFORE the
//    market-wide grid; a single-sector index folds its Sectors card into one line at the head of the map;
//  - the map fills its card: one group is one balanced grid across the width (12 tiles that fit 10 a row draw 6 + 6),
//    several sectors share each row by company count; no height cap, no inner scroll;
//  - every one of the tracked indices (the one list, lib/indices.js) gets its day line, and one failed read never empties
//    the others; an index with no line says so in words.
// Fails on the old code: the heatmap was a full row under every card, laid out in CSS columns of 168 px with a max-height
// and overflow auto; the page read the day lines of NIFTY and BANKNIFTY only. SIMULATED rows; fixed clock.
import {readFileSync} from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {buildView, DashboardView, EveryIndexBody, IndexBlock, indexBlockCards, dashboardCards} from '../components/dashboard/Dashboard.jsx';
import {HeatBody, IndexToday, balancedCols} from '../components/dashboard/parts.jsx';
import {readSparks} from '../components/dashboard/IndexSpark.jsx';
import {everyIndexRows} from '../components/dashboard/model.js';
import {INDEX_ROOTS} from '../lib/indices.js';
import {configContext} from './support/config-context.js';

const read = rel => readFileSync(fileURLToPath(new URL(rel, import.meta.url)), 'utf8');
const D = '2026-10-08';
const NOW = Date.parse(`${D}T11:42:07+05:30`);
const config = configContext();
const noop = () => {};
const set = {index: noop, heatMode: noop, moversBasis: noop, research: noop, focus: noop};
const item = (symbol, pct, sector) => ({symbol, companyName: symbol, sector, currentPrice: 100, dayChangePct: pct, quoteStatus: 'VALID',
  quoteTimestamp: `${D}T11:41:00+05:30`});
const row = (symbol, last) => ({symbol, name: symbol, last, change: 10, percent_change: 0.4, open: last - 5, high: last + 20, low: last - 30,
  previous_close: last - 10, timestamp: `${D}T11:42:07+05:30`});
const insight = {error: '', data: {orchestrator: {status: 'VALID', observed_at: `${D}T11:42:07+05:30`},
  indices: INDEX_ROOTS.map((s, i) => row(s, 1000 + i * 100))}};
const FIN = ['HDFCBANK', 'ICICIBANK', 'SBIN', 'KOTAKBANK', 'AXISBANK', 'BAJFINANCE', 'BAJAJFINSV', 'SHRIRAMFIN', 'HDFCLIFE', 'SBILIFE', 'CHOLAFIN', 'PFC'];
const finUniverse = {name: 'NIFTY FIN SERVICE', status: 'OK', error: '', items: FIN.map((s, i) => item(s, (i % 2 ? -1 : 1) * (0.2 + i / 10), 'Financial Services'))};
const manyUniverse = {name: 'NIFTY 50', status: 'OK', error: '', items: [item('BEL', 2.05, 'Capital Goods'), item('LT', 1.6, 'Capital Goods'),
  item('INFY', -1.1, 'Information Technology'), item('TCS', -0.7, 'Information Technology'), item('ITC', 0.3, 'Fast Moving Consumer Goods')]};
const viewOf = (index, universe, heatMode = 'sector') => {
  const ui = {index, selected: index === 'FINNIFTY' ? 'NSE:NIFTY FIN SERVICE' : 'NSE:NIFTY 50', heatMode, moversBasis: 'prev', research: ''};
  return {ui, view: buildView({config, now: NOW, insight, universe, catalogue: {rows: []}, monitor: {data: {events: []}, error: ''},
    plan: {data: null, error: ''}, news: {data: null, error: ''}, ui})};
};
const css = read('../components/dashboard/Dashboard.module.css').replace(/\/\*[\s\S]*?\*\//g, '');
const rule = sel => css.match(new RegExp(`(?:^|\\})\\s*${sel.replace(/[.[\]()'=]/g, '\\$&')}\\s*\\{([^}]*)\\}`))?.[1] ?? '';

describe('the index choice and what it drives sit together, before the market-wide cards', () => {
  it('the block holds the switcher, the chosen index\'s day, moves and heatmap; the grid holds none of them', () => {
    const {ui, view} = viewOf('FINNIFTY', finUniverse);
    const block = indexBlockCards({view, ui, set, universe: finUniverse, now: NOW});
    // T-4056: one sector keeps its Sectors card (it names the one sector): the same cards for every index
    expect(block.map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);
    expect(renderToStaticMarkup(<>{block.find(c => c.id === 'sectors').body}</>)).toContain('data-testid="one-sector"');
    expect(block[0].title).toBe('Fin NIFTY today');
    const grid = dashboardCards({view, ui, set, universe: finUniverse, now: NOW}).map(c => c.id);
    for (const id of ['index-today', 'moves', 'sectors', 'heat', 'n50', 'bank']) expect(grid).not.toContain(id);
    const html = renderToStaticMarkup(<IndexBlock value="FINNIFTY" onChoose={noop} cards={block} />);
    expect(html.indexOf('data-testid="home-index-bar"')).toBeLessThan(html.indexOf('data-card="index-today"'));
    expect(html).toContain('data-card="heat"');
    expect(html).toMatch(/aria-pressed="true"[^>]*>Fin NIFTY/);
  });
  it('on the page the index block comes before the card grid', () => {
    const {ui, view} = viewOf('FINNIFTY', finUniverse);
    const html = renderToStaticMarkup(<DashboardView view={view} ui={ui} set={set} universe={finUniverse} now={NOW} />);
    const blockAt = html.indexOf('data-testid="home-index-block"');
    expect(blockAt).toBeGreaterThan(-1);
    expect(blockAt).toBeLessThan(html.indexOf('data-card="heat"'));
    expect(html.indexOf('data-card="heat"')).toBeLessThan(html.indexOf('data-card="every-index"') === -1 ? Infinity : html.indexOf('data-card="every-index"'));
    expect(html).not.toContain('data-full-row=""');   // the map is no longer a full row under every card
  });
  it('several sectors keep the Sectors card in the block', () => {
    const {ui, view} = viewOf('NIFTY', manyUniverse);
    expect(indexBlockCards({view, ui, set, universe: manyUniverse, now: NOW}).map(c => c.id)).toEqual(['index-today', 'moves', 'sectors', 'heat', 'events']);
  });
});

describe('the heatmap fills its card for any index', () => {
  it('balanced columns: never a short last row of one or two, never narrower than a tile', () => {
    expect(balancedCols(870, 12, 80, 2)).toBe(6);      // fits 10 a row: 6 + 6, not 10 + 2
    expect(balancedCols(870, 20, 80, 2)).toBe(10);
    expect(balancedCols(870, 50, 80, 2)).toBe(10);
    expect(balancedCols(870, 3, 80, 2)).toBe(3);       // three tiles share the whole width
    expect(balancedCols(343, 12, 80, 2)).toBe(4);      // a phone card: 4 a row, 3 rows
    expect(balancedCols(0, 12, 80, 2)).toBeNull();     // width unknown: the CSS fills as many as fit
  });
  it('one sector: one grid across the width, the sector named once at the head (name, move with its sign, count)', () => {
    const {view} = viewOf('FINNIFTY', finUniverse);
    expect(view.groups).toHaveLength(1);
    const html = renderToStaticMarkup(<HeatBody universe={finUniverse} groups={view.groups} mode="sector" onOpen={noop} fresh={{stale: false}} />);
    expect(html).toMatch(/data-single=""/);
    expect(html).toContain('data-testid="heat-one-sector"');
    expect(html).toMatch(/Financials<\/span><em[^>]*>(▲ \+|▼ −)/);
    expect(html).toContain('12 companies');
    expect(html).not.toMatch(/class="[^"]*sector[^"]*"[^>]*data-sector/);   // no framed narrow block
    expect((html.match(/<button type="button"/g) || []).length).toBe(12);   // every tile a button (keyboard reachable)
    expect(html).toMatch(/aria-label="HDFCBANK ▲ \+/);                      // the move in words and sign, not colour alone
  });
  it('By move on a one-sector index keeps the sector line; several sectors share each row by company count', () => {
    const fin = viewOf('FINNIFTY', finUniverse, 'move').view;
    expect(fin.groups[0].name).toBe('Financial Services');
    const {view} = viewOf('NIFTY', manyUniverse);
    const html = renderToStaticMarkup(<HeatBody universe={manyUniverse} groups={view.groups} mode="sector" onOpen={noop} fresh={{stale: false}} />);
    expect(html).toMatch(/data-sector="Capital Goods"[^>]*style="--sector-n:2"/);
    expect(html).toMatch(/data-sector="Fast Moving Consumer Goods"[^>]*style="--sector-n:1"/);
    expect(html).not.toContain('heat-one-sector');
  });
  it('the map grows with its card: no height cap and no inner scroll; one-group grid reads the balanced column count', () => {
    expect(rule('.heat')).not.toMatch(/max-height|overflow(-y)?:\s*(auto|scroll)/);
    expect(rule('.heatMap[data-single]')).toMatch(/var\(--heat-cols, auto-fill\)/);
    // T-3901: the block is the page grid's columns (--home-cols from layout.json grid); with the map bounded
    // (HEAT_MAX_PX) every column's last card stretches to the row's end, as the grid levels its columns
    expect(rule('.focusCol')).toMatch(/flex:\s*1 1 0/);
    expect(rule(".focusCol[data-span='2']")).toMatch(/flex-grow:\s*2/);
    expect(css).not.toMatch(/flex:\s*1 1 300px/);
  });
  it('every selector of the Home stylesheet names a local class (a bare attribute or element selector broke a deploy)', () => {
    const selectors = [...css.replace(/@media[^{]*\{/g, '').matchAll(/([^{}]+)\{[^{}]*\}/g)].flatMap(m => m[1].split(',').map(s => s.trim())).filter(Boolean);
    expect(selectors.length).toBeGreaterThan(50);
    expect(selectors.filter(s => !/[.#][A-Za-z_]/.test(s.replace(/:global\((?:[^()]|\([^()]*\))*\)/g, '')) && !/^(from|to|\d+%)$/.test(s))).toEqual([]);
  });
});

describe('a day line for every tracked index', () => {
  it('reads every index of the one list; a failed read leaves that index without a line, the others keep theirs', async () => {
    const asked = [];
    const get = async url => {
      const symbol = new URL(url, 'http://x').searchParams.get('symbol');
      asked.push(symbol);
      if (symbol === 'BANKEX') return {ok: false, status: 503, json: async () => ({})};
      if (symbol === 'SENSEX50') throw new Error('network');
      return {ok: true, json: async () => ({candles: [{date: `${D}T09:15:00+05:30`, close: 1}, {date: `${D}T09:20:00+05:30`, close: 2}]})};
    };
    const lines = await readSparks(INDEX_ROOTS, {live: false}, get);
    expect(asked.sort()).toEqual([...INDEX_ROOTS].sort());
    expect(INDEX_ROOTS).toHaveLength(9);
    expect(lines.BANKEX).toEqual([]);
    expect(lines.SENSEX50).toEqual([]);
    expect(lines.FINNIFTY).toEqual([1, 2]);
    expect(lines.NIFTYFPI).toEqual([1, 2]);
  });
  it('Every index draws a line on each of its rows; the chart card says when an index has no line', () => {
    const rows = everyIndexRows(insight.data.indices, {chosen: 'NIFTY'});
    const sparks = Object.fromEntries(INDEX_ROOTS.map(s => [s, s === 'BANKEX' ? [] : [1, 2, 3]]));
    const html = renderToStaticMarkup(<EveryIndexBody rows={rows} chosen="NIFTY" sparks={sparks} />);
    expect((html.match(/data-testid="idx-spark"/g) || []).length).toBe(9);
    expect((html.match(/data-state="line"/g) || []).length).toBe(8);
    expect((html.match(/data-state="none"/g) || []).length).toBe(1);
    const day = renderToStaticMarkup(<IndexToday row={insight.data.indices[6]} phase={{id: 'SESSION'}} spark={[]} />);
    expect(day).toContain('No day line recorded for this index yet');
    expect(renderToStaticMarkup(<IndexToday row={insight.data.indices[6]} phase={{id: 'SESSION'}} spark={[1, 2, 3]} />)).not.toContain('No day line');
  });
});
