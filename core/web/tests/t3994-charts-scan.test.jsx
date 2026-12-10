// T-3994 / T-4192 (live 19 Nov 2026, after the 16:05 release): the Charts menu still wrote 'NIFTY NOV 25400 CE' and
// 'BANKNIFTY JAN FUT' for a leg, and a leg with no display name wrote its bare trading symbol; an index option filed under
// an exchange root (MIDCPNIFTY, NIFTYNXT50) said the root, not the index's name. Root cause: the menu and the chart title
// named a leg from the service's raw name instead of the one contract wording (trades-words shortContract, then an index
// root said as its plain name through lib/indices traderName, in chart/model contractLabel). This scan renders the whole Charts page with legs of
// every index root and fails on any raw code in what a reader sees. SIMULATED legs, fixed clock; visible text only.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {configContext} from './support/config-context.js';

vi.mock('../lib/get-json', () => ({getJson: async () => ({items: []})}));

const {ChartsView} = await import('../components/chart/ChartsView.jsx');
const {deriveChart} = await import('../components/chart/derive.js');
const {resolveView, contractLabel} = await import('../components/chart/model.js');
const {railSections} = await import('../components/chart/rail-model.js');
const {CHART_INDICATORS_DEFAULT} = await import('../components/chart/catalogue.js');
const {LEVEL_GROUPS_DEFAULT} = await import('../lib/chart-history.js');
const {INDEX_LIST} = await import('../lib/indices.js');

const NOW = Date.parse('2026-11-18T11:16:00+05:30');
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const CANDLES = Array.from({length: 8}, (_, i) => {
  const time = Math.floor(Date.parse('2026-11-18T09:15:00+05:30') / 1000) + i * 900;
  return {time, open: 100 + i, high: 101 + i, low: 99 + i, close: 100.5 + i, volume: 10};
});
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const noop = () => {};
// a code a reader should never see: an exchange root of an index with its own name, or a Kite trading symbol
const CODES = /\b(BANKNIFTY|FINNIFTY|MIDCPNIFTY|NIFTYNXT50|NIFTYFPI|SENSEX50)\b|\b[A-Z]+\d{2}[A-Z0-9]{1,3}\d{3,6}(CE|PE)\b|\b[A-Z]+\d{2}[A-Z]{3}FUT\b/;
const found = html => text(html).match(CODES)?.[0] || null;

const leg = (id, name, extra = {}) => ({id, status: 'OPEN', side: 'BUY', quantity: 75, exchange: 'NFO', kind: 'OPTION', opened_at: '2026-11-18T09:20:00+05:30', display_name: name, ...extra});
const LEGS = [
  leg(1, 'NIFTY NOV 25400 CE', {tradingsymbol: 'NIFTY26NOV25400CE'}),
  leg(2, 'BANKNIFTY JAN FUT', {tradingsymbol: 'BANKNIFTY27JANFUT', kind: 'FUTURE'}),
  leg(3, 'MIDCPNIFTY NOV 14375 CE', {tradingsymbol: 'MIDCPNIFTY26NOV14375CE'}),
  leg(4, 'NIFTYNXT50 17th w NOV 72100 PE', {tradingsymbol: 'NIFTYNXT5026N1772100PE'}),
  leg(5, undefined, {tradingsymbol: 'FINNIFTY26NOV24000CE'}),   // the service sent no display name
];

function page(view, positions) {
  const d = deriveChart({payload: {symbol: view.chartSymbol, candles: CANDLES, source: 'kite', levels: {}, is_index: view.indexSeries}, timeframe: '15minute',
    nowSec: Math.floor(NOW / 1000), config, view, groupsOn: LEVEL_GROUPS_DEFAULT, range: '1D'});
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><ChartsView d={d} view={view} sections={railSections({positions})} selectedKey=""
      range="1D" timeframe="15minute" indOn={CHART_INDICATORS_DEFAULT} groupsOn={LEVEL_GROUPS_DEFAULT} loading={false} note="" readout="" symbolIdeas={[]} stockValue=""
      onSelect={noop} onStockChange={noop} onStockSubmit={noop} onRange={noop} onTimeframe={noop} onRefresh={noop} onFocusLevel={noop} onToggleTable={noop}
      onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} /></QueryClientProvider>);
  } finally { client.clear(); }
}

describe('T-3994: the rendered Charts page shows no raw index or contract code', () => {
  it('the menu rows of legs on every index root read as names', () => {
    const html = page(resolveView({kind: 'index', symbol: 'NIFTY'}, []), LEGS);
    expect(found(html)).toBeNull();
    const words = text(html);
    expect(words).toContain('NIFTY Nov 25400 Call');
    expect(words).toContain('Bank NIFTY Jan future');
    expect(words).toContain('Midcap NIFTY Nov 14375 Call');
    expect(words).toContain('NIFTY Next 50 17 Nov 72100 Put');
    expect(words).toContain('Fin NIFTY Nov 24000 Call');
  });
  it('the chart of a leg is titled by its name, whatever root its contract is filed under', () => {
    for (const l of LEGS) expect([l.id, found(page(resolveView({kind: 'trade', id: l.id}, LEGS), LEGS))]).toEqual([l.id, null]);
  });
  it('a leg with no display name is named from its trading symbol, never by it', () => {
    expect(contractLabel(LEGS[4])).toBe('Fin NIFTY Nov 24000 Call');
  });
  it('every index root in the list is said by its display name inside a contract', () => {
    for (const i of INDEX_LIST) expect(contractLabel({display_name: `${i.symbol} NOV 100 CE`}), i.symbol).toBe(`${['NIFTY', 'SENSEX', 'BANKEX'].includes(i.symbol) ? i.symbol : i.label} Nov 100 Call`);
  });
});
