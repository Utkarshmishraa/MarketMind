// T-3272 Charts rebuild (owner 8 Nov 2026): one prepared read per chart view, a failed part says "could not be read"
// with its reason (the trade journal included, never an empty "no trades"), no ticket numbers or ALL_CAPS codes on
// screen, small files, and the page opens at once on a link, the last chart or NIFTY. Fails on the old page: it chained
// the positions -> candles -> journal -> OI reads, turned a failed journal read into an empty list and lived in a
// 700-line LiveChart.jsx. Mocked reads, a fixed clock; every candle, leg and fill is SIMULATED.
import {readFileSync, readdirSync} from 'node:fs';
import {join} from 'node:path';
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {configContext} from './support/config-context.js';

const reads = vi.hoisted(() => []);
const CANDLES = vi.hoisted(() => Array.from({length: 30}, (_, i) => {
  const time = Math.floor(Date.parse('2026-11-06T09:15:00+05:30') / 1000) + i * 900;
  return {time, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 10};
}));
vi.mock('../lib/get-json', () => ({getJson: async (url) => { reads.push(String(url)); return {items: []}; }}));

const {ChartsView} = await import('../components/chart/ChartsView.jsx');
const {default: PairedChart} = await import('../components/chart/PairedChart.jsx');
const {deriveChart} = await import('../components/chart/derive.js');
const {resolveView} = await import('../components/chart/model.js');
const {resolvePair} = await import('../components/chart/pairing.js');
const {railSections} = await import('../components/chart/rail-model.js');
const {partProblem, viewUrl} = await import('../components/chart/use-chart-view.js');
const {openingChart} = await import('../components/chart/ChartsPage.jsx');
const {whyTexts} = await import('../lib/chart-teaching.js');
const {CHART_INDICATORS_DEFAULT} = await import('../components/chart/catalogue.js');
const {LEVEL_GROUPS_DEFAULT} = await import('../lib/chart-history.js');

const WEB = join(__dirname, '..');
const NOW = Date.parse('2026-11-06T15:27:30+05:30');   // a Friday, inside the closing auction
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const CODE = /\b[A-Z][A-Z0-9]*_[A-Z0-9_]+\b/;   // FILLS_FIFO_V1, CM_CAS, NOT_CAPTURED_YET, KITE_STALE ...
const TICKET = /\b(T|R|D|KT|AT)-\d{2,4}\b/;
const LEG = {id: 'P1', tradingsymbol: 'NIFTY26N1125600CE', display_name: 'NIFTY 11th w NOV 25600 CE', underlying: 'NIFTY', kind: 'OPTION', option_type: 'CE',
  expiry: '2026-11-11', exchange: 'NFO', product: 'MIS', side: 'BUY', quantity: 75, status: 'OPEN', opened_at: '2026-11-06T09:31:00+05:30',
  opened_at_basis: 'FIRST_FILL', levels: {}, level_sources: {mia: {status: 'AVAILABLE', initial_stop: 100, stop: 100, targets: [140]}, yours: {}}};
const noop = () => {};
function page(view, d, extra = {}) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={railSections({positions: [LEG]})} selectedKey=""
      range="1D" timeframe="5minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT, mine: true}} loading={false} note="" readout="" showTable
      symbolIdeas={[]} stockValue="" onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop}
      onFocusLevel={noop} onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} {...extra} /></QueryClientProvider>);
  } finally { client.clear(); }
}
const derived = view => deriveChart({payload: {symbol: view.chartSymbol, candles: CANDLES, source: 'kite', levels: {}, is_index: view.indexSeries},
  timeframe: '5minute', nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT, mine: true}});

describe('T-3272 the one chart view read', () => {
  it('asks for the chart, its underlying pane and, only when a switch is on, the OI; the owner\'s leg reads the private route', () => {
    const view = resolveView({kind: 'trade', id: 'P1'}, [LEG]);
    const pair = resolvePair({symbol: LEG.tradingsymbol, exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION'});
    const url = new URL(viewUrl('http://x', view, pair, {timeframe: '15minute', range: '1D', mine: true}));
    expect(url.pathname).toBe('/zerodha/chart/view/mine');
    expect(Object.fromEntries(url.searchParams)).toEqual({symbol: 'NIFTY26N1125600CE', interval: '15minute', range: '1D', exchange: 'NFO', underlying: 'NIFTY'});
    const index = new URL(viewUrl('http://x', resolveView({kind: 'index', symbol: 'NIFTY'}, []), null, {timeframe: 'week', range: '1Y', oi: 'NIFTY'}));
    expect(index.pathname).toBe('/zerodha/chart/view');
    expect(Object.fromEntries(index.searchParams)).toEqual({symbol: 'NIFTY', interval: 'day', range: '1Y', oi: 'NIFTY'});   // a week chart reads day candles
  });

});

describe('T-3272 a part that could not be read says so, with its reason', () => {
  const view = resolveView({kind: 'trade', id: 'P1'}, [LEG]);
  it('the trade journal: "Fills could not be read (why)", never an empty fills count or "no trades"', () => {
    for (const journal of [{status: 'NOT_CAPTURED_YET', reason: 'no fills captured from Kite since the broker started', items: []},
      {status: 'UNAVAILABLE', reason: 'the fills capture failed (TokenException)', items: []}]) {
      const words = partProblem(journal, 'Fills');
      const html = page(view, derived(view), {journalProblem: words, fills: []});
      const card = html.split('data-testid="live-chart-your-trade"')[1].split('</section>')[0];
      expect(text(card)).toContain(`Fills could not be read (${journal.reason})`);
      expect(card).toContain('data-state="unreadable"');
      expect(card).not.toMatch(/Fills 0|no trades/i);
    }
    expect(partProblem({status: 'AVAILABLE', items: []}, 'Fills')).toBe('');
    const ok = page(view, derived(view), {journalProblem: '', fills: []});
    expect(text(ok.split('data-testid="live-chart-your-trade"')[1].split('</section>')[0])).toContain('Fills not read');   // T-4282: an open trade has its entry fill; none read is not "0"
  });

  it('the ideas part and the underlying pane name their reason too', () => {
    const html = page(view, derived(view), {ideasProblem: partProblem({status: 'UNAVAILABLE', reason: 'the ideas service answered HTTP 503'}, 'Ideas')});
    expect(text(html)).toContain('Ideas could not be read (the ideas service answered HTTP 503)');
    expect(html.split('data-testid="live-chart-ideas"')[1].split('</section>')[0]).not.toContain('No idea on this chart');
    const pair = resolvePair({symbol: LEG.tradingsymbol, exchange: 'NFO', underlying: 'NIFTY', kind: 'OPTION'});
    reads.length = 0;
    const client = new QueryClient();
    const pane = renderToStaticMarkup(<QueryClientProvider client={client}><PairedChart pair={pair} range="1D" timeframe="5minute" nowMs={NOW}
      panes={{contract: {node: <div />, closed: []}, underlying: {history: {body: {status: 'UNAVAILABLE', reason: 'Kite login expired', candles: []}, refetch: noop}}}} /></QueryClientProvider>);
    client.clear();
    expect(text(pane)).toMatch(/Could not read the NIFTY 50 candles/);
    expect(reads).toEqual([]);   // the handed-in pane reads nothing of its own
  });
});

describe('T-3272 more information, less text', () => {
  it('no ticket number or ALL_CAPS code on screen, in the help lines or in the menu (closing auction, a leg, help open)', () => {
    for (const view of [resolveView({kind: 'trade', id: 'P1'}, [LEG]), resolveView({kind: 'stock', symbol: 'RELIANCE'}, []), resolveView({kind: 'index', symbol: 'NIFTY'}, [])]) {
      const shown = text(page(view, derived(view), {journalProblem: partProblem({status: 'NOT_CAPTURED_YET', reason: 'no fills captured yet'}, 'Fills')}));
      expect(shown).not.toMatch(TICKET);
      expect(shown).not.toMatch(CODE);
    }
    for (const line of Object.values(whyTexts({freezeStart: '15:20', freezeEnd: '15:30', foClose: '15:30'}))) {
      expect(line).not.toMatch(TICKET);
      expect(line).not.toMatch(CODE);
      expect(line.length).toBeLessThan(170);   // one short line behind its "?"
    }
  });

  it('the last price is a label, a number and one status word', () => {
    const view = resolveView({kind: 'stock', symbol: 'RELIANCE'}, []);
    const html = page(view, derived(view));
    const pill = text(html.split('data-testid="live-chart-last-price"')[1].split('</span>')[0].replace(/^[^>]*>/, ''));
    expect(pill.trim()).toMatch(/^Last [\d,.]+ · (Live|Delayed|Stale|Frozen|Closed|Unavailable)$/);
  });
});

describe('T-3272 the page opens at once', () => {
  it('a chart link, else the last chart on this browser, else NIFTY; an alert link opens its contract on its timeframe', () => {
    expect(openingChart('', null).selection).toEqual({kind: 'index', symbol: 'NIFTY'});
    expect(openingChart('', {kind: 'stock', symbol: 'TCS'}).selection).toEqual({kind: 'stock', symbol: 'TCS'});
    expect(openingChart('?symbol=INFY', {kind: 'stock', symbol: 'TCS'}).selection).toMatchObject({symbol: 'INFY'});
    const alert = openingChart('?symbol=NIFTY&kind=index&at=2026-11-06T10:00:00%2B05:30&contract=NIFTY26N1125600CE&exchange=NFO&tf=5minute', null);
    expect(alert.selection).toEqual({kind: 'stock', symbol: 'NIFTY26N1125600CE', exchange: 'NFO'});
    expect(alert.timeframe).toBe('5minute');
    expect(alert.replay.chartSymbol).toBe('NIFTY26N1125600CE');
  });
});

describe('T-3272 small files', () => {
  it('no Charts module is over 400 lines and the page code stays under a few thousand', () => {
    const dir = join(WEB, 'components', 'chart');
    const sizes = readdirSync(dir).filter(f => /\.(jsx?|tsx?)$/.test(f)).map(f => [f, readFileSync(join(dir, f), 'utf8').split('\n').length]);
    expect(sizes.filter(([, n]) => n > 400)).toEqual([]);
    expect(sizes.reduce((sum, [, n]) => sum + n, 0)).toBeLessThan(4000);
  });
});
