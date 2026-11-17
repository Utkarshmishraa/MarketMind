// Owner 16 Nov 2026: the Option chain page offers every index the app follows, not only NIFTY and BANKNIFTY: the index
// picker, the Direction by index rows and Find a contract name each index of the shared list (the ideas service's
// config/context `indices`, from core/config/instruments.yaml), and an index without a recorded chain says "not recorded".
// Fails on the old code: the picker, the meters and the Find a contract line were the four hard-coded NSE indices, and
// SENSEX opened as a stock. Mocked list (a SENSEX row not recorded), fixed clock; behaviour only.
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {coverageLine, indexList, notRecordedLine, recordedSymbols} from '../components/market-insight/lib/index-list.js';
import {researchSymbol, symbolPicks} from '../components/market-insight/research-model.js';
import {directionMeters} from '../components/market-insight/direction-meter.js';
import {optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';

vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams('symbol=SENSEX')}));
vi.mock('next/link', () => ({default: ({href, children, scroll: _s, prefetch: _p, ...rest}) => <a href={href} {...rest}>{children}</a>}));

const CONTEXT = {indices: [
  {symbol: 'NIFTY', label: 'NIFTY 50', exchange: 'NSE', recorded: true},
  {symbol: 'BANKNIFTY', label: 'BANK NIFTY', exchange: 'NSE', recorded: true},
  {symbol: 'FINNIFTY', label: 'NIFTY FIN SERVICE', exchange: 'NSE', recorded: true},
  {symbol: 'MIDCPNIFTY', label: 'NIFTY MIDCAP SELECT', exchange: 'NSE', recorded: true},
  {symbol: 'SENSEX', label: 'BSE SENSEX', exchange: 'BSE', recorded: false},
]};
const LIST = indexList(CONTEXT);
const text = h => h.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ').trim();

describe('the shared index list', () => {
  it('is read from config/context, never named in the page; null while unread', () => {
    expect(indexList(null)).toBeNull();
    expect(LIST.map(i => i.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
    expect(recordedSymbols(LIST)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY']);
    // the client fixture is the real payload: every instruments.yaml index, SENSEX among them, recorded (T-3662: every
    // index row naming an F&O root has its chain recorded, SENSEX from the BFO list)
    const fixture = JSON.parse(readFileSync(new URL('./fixtures/config-context.json', import.meta.url), 'utf8'));
    const real = indexList(fixture);
    expect(real.map(i => i.symbol)).toEqual(expect.arrayContaining(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']));
    expect(real.find(i => i.symbol === 'SENSEX').recorded).toBe(true);
  });

  it('the picker offers every index; SENSEX is an index (not a stock) without a recorded chain', () => {
    expect(symbolPicks({indices: LIST}).indices.map(i => [i.symbol, i.recorded])).toEqual([
      ['NIFTY', true], ['BANKNIFTY', true], ['FINNIFTY', true], ['MIDCPNIFTY', true], ['SENSEX', false]]);
    // the label is the Charts index name (T-3662: SENSEX now has a chain, so it is one of the Charts indices)
    expect(researchSymbol('SENSEX', LIST)).toMatchObject({symbol: 'SENSEX', kind: 'index', recorded: false, label: 'SENSEX'});
    expect(researchSymbol('FINNIFTY', LIST)).toMatchObject({kind: 'index', recorded: true});
    expect(researchSymbol('TCS', LIST)).toMatchObject({kind: 'stock', recorded: false});
  });

  it('Direction by index has a row per index; one without a recorded chain says Not recorded', () => {
    const rows = directionMeters({}, LIST);
    expect(rows.map(r => r.symbol)).toEqual(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']);
    expect(rows.find(r => r.symbol === 'SENSEX')).toMatchObject({word: 'Not recorded', score: null});
    expect(rows.find(r => r.symbol === 'MIDCPNIFTY').word).not.toBe('Not recorded');
  });

  it('Find a contract names the recorded indices and the ones not recorded', () => {
    expect(coverageLine(LIST)).toMatch(/Recorded: NIFTY 50, Bank NIFTY, Fin NIFTY, Midcap NIFTY. Not recorded: SENSEX./);   // T-3813: the one display names
    const screen = optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
      ui: {bandWhy: '', aWhy: false, term: '', learn: false}, now: F.NOW, actions: new Proxy({}, {get: () => () => {}}),
      renderers: FIXTURE_RENDERERS, data: {...SCREEN_DATA, direction: {}}, placed: true, indices: LIST});
    const find = renderToStaticMarkup(<>{screen.cards.find(c => c.id === 'find').body}</>);
    expect(text(find)).toContain('Not recorded: SENSEX');
    expect(screen.cards.find(c => c.id === 'direction').face).toMatch(/SENSEX Not recorded/);
  });

  it('the page for an index without a recorded chain: the picker marks it, a card says not recorded in plain words', async () => {
    const {default: ResearchPage} = await import('../components/market-insight/ResearchPage.jsx');
    const {QUERY_KEYS} = await import('../hooks/query-core');
    const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity, enabled: false}}});
    client.setQueryData(QUERY_KEYS.configContext, CONTEXT);
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><ResearchPage initialParams={{symbol: 'SENSEX'}} /></QueryClientProvider>);
    client.clear();
    expect(html).toMatch(/data-kind="index"/);
    for (const sym of ['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX']) expect(html).toContain(`data-index="${sym}"`);
    expect(html).toMatch(/data-index="SENSEX" data-recorded="no"[^>]*>SENSEX<span[^>]*> · not recorded<\/span>/);
    expect(html).toContain('data-testid="research-not-recorded"');
    expect(text(html)).toContain(notRecordedLine({label: 'SENSEX'}));
    expect(html).not.toContain('data-testid="research-options-detail"');   // no option reads for it
  });
});
