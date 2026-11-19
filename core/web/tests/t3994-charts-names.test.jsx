// T-3994, Charts part (click audit 17 Nov 2026; still live 19 Nov on build 66cda2d3): the Charts page wrote service
// codes where a name belongs: the line under the chart 'BANKNIFTY · 15m' and 'TITAN26NOV4950CE · 15m', the pane title
// 'NIFTY26NOV25150CE · option', the card 'Market mood · NIFTYNXT50', the list row 'NIFTY BANK' and the level line
// 'CE LEVEL 1,347.30'. Root cause: each wrote the chart's symbol (or the list's side code) straight to the screen instead
// of the one index name list (lib/indices indexName) and the one Kite contract name (lib/personal-trades
// kiteDisplayName). Every case fails on the old code. SIMULATED candles, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {configContext} from './support/config-context.js';

vi.mock('../lib/get-json', () => ({getJson: async () => ({items: []})}));

const {ChartsView} = await import('../components/chart/ChartsView.jsx');
const {deriveChart} = await import('../components/chart/derive.js');
const {resolveView} = await import('../components/chart/model.js');
const {railSections} = await import('../components/chart/rail-model.js');
const {railRowFace} = await import('../components/chart/ChartRail.jsx');
const {listLevelLines, listRow} = await import('../components/chart/evening-lists.js');
const {oiOverlay} = await import('../components/chart/oi-levels.js');
const {CHART_INDICATORS_DEFAULT} = await import('../components/chart/catalogue.js');
const {LEVEL_GROUPS_DEFAULT} = await import('../lib/chart-history.js');
const {INDEX_LIST, indexName} = await import('../lib/indices.js');

const NOW = Date.parse('2026-11-18T11:16:00+05:30');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const CANDLES = Array.from({length: 8}, (_, i) => {
  const time = Math.floor(Date.parse('2026-11-18T09:15:00+05:30') / 1000) + i * 900;
  return {time, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 10};
});
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const noop = () => {};
function page(view, candles = CANDLES) {
  const d = deriveChart({payload: {symbol: view.chartSymbol, candles, source: 'kite', levels: {}, is_index: view.indexSeries}, timeframe: '15minute',
    nowSec: Math.floor(NOW / 1000), config, view, groupsOn: LEVEL_GROUPS_DEFAULT, range: '1D'});
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={railSections({positions: []})} selectedKey=""
      range="1D" timeframe="15minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={LEVEL_GROUPS_DEFAULT} loading={false} note="" readout="" symbolIdeas={[]} stockValue=""
      onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop} onFocusLevel={noop} onToggleTable={noop}
      onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} /></QueryClientProvider>);
  } finally { client.clear(); }
}
const part = (html, testid) => { const at = html.indexOf(`data-testid="${testid}"`); return at < 0 ? '' : text(html.slice(html.lastIndexOf('<', at), html.indexOf('</', at))); };

const LABEL_WORDS = new Set(INDEX_LIST.flatMap(i => i.label.toUpperCase().split(/\s+/)));

describe('T-3994 Charts names an index by the one display-name list', () => {
  it('every index: the line under the chart, the pane title and the Market mood card use its display name, never its code', () => {
    for (const index of INDEX_LIST.filter(i => i.label.toUpperCase() !== i.symbol)) {
      const html = page(resolveView({kind: 'index', symbol: index.symbol}, []));
      expect(part(html, 'live-chart-legend'), index.symbol).toMatch(new RegExp(`^ ?${index.label.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')} · 15m · `));
      expect(part(html, 'paired-chart-title'), index.symbol).toContain(index.label);
      expect(text(html.slice(html.indexOf('id="live-chart-mood"'), html.indexOf('</h2>', html.indexOf('id="live-chart-mood"')))), index.symbol).toContain(`Market mood · ${index.label}`);
      // the code is nowhere a word on the page (NIFTY and SENSEX are words of the names themselves)
      if (!LABEL_WORDS.has(index.symbol)) expect(text(html).split(/[\s·:,.()]+/), index.symbol).not.toContain(index.symbol);
    }
  });

  it('the option-chain notes under the chart name the index too', () => {
    expect(oiOverlay(null, {on: {support: true}, symbol: 'BANKNIFTY'}).note).toBe('Reading the Bank NIFTY option chain…');
    expect(oiOverlay(null, {on: {support: true}, symbol: 'NIFTYNXT50', error: 'no answer'}).note).toBe('Option chain of NIFTY Next 50 unavailable (no answer); no OI levels drawn.');
  });

  it('an index pane is in index points, a stock or a contract in rupees', () => {
    expect(part(page(resolveView({kind: 'index', symbol: 'NIFTY'}, [])), 'paired-chart-unit')).toContain('index points');
    expect(part(page(resolveView({kind: 'stock', symbol: 'RELIANCE'}, [])), 'paired-chart-unit')).toContain('₹');
  });
});

describe('T-3994 Charts names a contract as Kite names it', () => {
  it('a contract opened by its code alone: monthly, weekly and future, in the title and under the chart; the code stays the tooltip', () => {
    const titan = resolveView({kind: 'stock', symbol: 'TITAN26NOV4950CE', exchange: 'NFO'}, []);
    expect(titan.title).toBe('TITAN NOV 4950 CE');
    expect(titan.chartSymbol).toBe('TITAN26NOV4950CE');   // the read still asks for the code
    expect(resolveView({kind: 'stock', symbol: 'NIFTY26N1725450CE', exchange: 'NFO'}, []).title).toBe('NIFTY 17th w NOV 25450 CE');
    expect(resolveView({kind: 'stock', symbol: 'BANKNIFTY27JANFUT', exchange: 'NFO'}, []).title).toBe('BANKNIFTY JAN FUT');
    const html = page(titan);
    expect(part(html, 'live-chart-legend')).toMatch(/^ ?TITAN NOV 4950 CE · 15m · /);
    expect(html).toMatch(/title="TITAN26NOV4950CE"/);
    expect(text(html)).not.toContain('TITAN26NOV4950CE');
  });
  it('a chart that came with its own name keeps it; a stock keeps its symbol', () => {
    expect(resolveView({kind: 'stock', symbol: 'TITAN26NOV4950CE', exchange: 'NFO', label: 'TITAN 4950 CE (idea)'}, []).title).toBe('TITAN 4950 CE (idea)');
    expect(resolveView({kind: 'stock', symbol: 'RELIANCE'}, []).title).toBe('RELIANCE');
  });
  it('an empty chart names the chart, not its code', () => {
    const html = page(resolveView({kind: 'stock', symbol: 'TITAN26NOV4950CE', exchange: 'NFO'}, []), []);
    expect(text(html)).toContain('No candles in this window for TITAN NOV 4950 CE.');
    expect(text(html)).not.toContain('TITAN26NOV4950CE');
  });
});

describe('T-3994 the lists and their level lines', () => {
  it('a list row of an index is named as its chart is, with its side in plain words', () => {
    const row = listRow({symbol: 'NIFTY BANK', plain: {direction: 'CE above the level'}, types: [{level: 62000}]});
    expect(row.label).toBe(`${indexName('BANKNIFTY')} · CE`);
    expect(railRowFace(row)).toMatchObject({name: 'Bank NIFTY', chip: 'Up'});
    expect(row.selection).toMatchObject({kind: 'index', symbol: 'BANKNIFTY'});
    expect(listRow({symbol: 'TITAN', plain: {direction: 'PE below the level'}, types: [{level: 1347.3}]}).label).toBe('TITAN · PE');
  });
  it('the level line on the chart says the side in the menu\'s own words, never the option code', () => {
    const titles = sel => listLevelLines(sel).map(l => l.title);
    expect(titles({levels: [{level: 1347.3, side: 'CE'}, {level: 1290, side: 'PE'}, {level: 1300, side: ''}]})).toEqual(['Up level 1,347.30', 'Down level 1,290.00', 'Level 1,300.00']);
  });
});
