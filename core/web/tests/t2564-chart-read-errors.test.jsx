// T-2564 (owner 31 Oct): when a Charts card's read fails it says what could not be read in plain words, the last good
// time (IST) when there is one, and a Retry that re-runs THAT read only (the chart's candles, one pane's candles, the
// quick view's candles, the entry alerts, the rail's list); the raw error is only under Details. Fails on the old code:
// "Chart unavailable: HTTP 503 ..." and "Entry alerts unavailable (GET /history/latest ...)" were on the face, and the
// rail and the entry alerts had no Retry. Failed-read fixtures in the query cache, mocked reads, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

const shown = vi.hoisted(() => []);
const reads = vi.hoisted(() => []);
vi.mock('../lib/get-json', () => ({getJson: async (url) => { reads.push(String(url)); return {items: [], candles: []}; }}));
vi.mock('../components/chart/quick-view-context', async (orig) => ({...(await orig()), useContractQuickView: () => ({open() {}, staleSeconds: 60, closed: false})}));
vi.mock('../components/ui/ErrorState', async (orig) => {
  const real = await orig();
  const Recorded = (props) => { shown.push(props); return real.default(props); };
  return {...real, default: Recorded};
});

const {LiveChartView} = await import('../components/chart/LiveChartView.jsx');
const {default: PairedChart} = await import('../components/chart/PairedChart.jsx');
const {default: OptionAlertWorkspace} = await import('../components/chart/OptionAlertWorkspace.jsx');
const {deriveChart} = await import('../components/chart/derive.js');
const {railModel, resolveView} = await import('../components/chart/model.js');
const {resolvePair} = await import('../components/chart/pairing.js');
const {CHART_INDICATORS_DEFAULT} = await import('../components/chart/catalogue.js');
const {LEVEL_GROUPS_DEFAULT} = await import('../lib/chart-history.js');
const {orchestratorBaseUrl} = await import('../lib/backend-transport');
const {configContext} = await import('./support/config-context.js');

const NOW = Date.parse('2026-10-30T11:00:00+05:30');
const AT = Date.parse('2026-10-30T10:58:00+05:30');
const RAW = 'HTTP 503 {"detail":"TimeoutError: kite history"}';
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const face = html => text(html.replace(/<details[^>]*data-part="detail"[\s\S]*?<\/details>/g, ''));
const take = () => shown.splice(0, shown.length);
/** a query that failed (no data), as React Query keeps it after its retries */
const failed = (client, queryKey) => client.getQueryCache().build(client, {queryKey}).setState({status: 'error', error: new Error(RAW), fetchStatus: 'idle', data: undefined});
function render(node, seed = () => {}) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, retryOnMount: false, gcTime: Infinity, staleTime: Infinity}}});   // a failed read stays failed at mount
  seed(client);
  return {html: renderToStaticMarkup(<QueryClientProvider client={client}>{node}</QueryClientProvider>), client};
}
const noop = () => {};

describe('T-2564 Charts: a failed read is a plain error with a scoped Retry', () => {
  it('the chart\'s candles and the rail\'s list: plain words on the face, Retry re-reads that read only', () => {
    vi.spyOn(Date, 'now').mockReturnValue(NOW);
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const d = deriveChart({payload: null, timeframe: '5minute', nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}, error: RAW});
    const onRefresh = vi.fn(), listRetry = vi.fn();
    take();
    const {html} = render(<LiveChartView d={d} view={view} sections={railModel({})} selectedKey="" range="1D" timeframe="5minute" basis="premium"
      indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false} symbolIdeas={[]} stockValue=""
      onSelect={noop} onStockChange={noop} onStockSubmit={noop} onBasis={noop} onRange={noop} onTimeframe={noop} onRefresh={onRefresh} onFocusLevel={noop}
      onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60}
      listError={{what: 'the Desk list', message: 'Rows may be stale.', detail: RAW, at: AT, retry: listRetry}} />);
    const f = face(html);
    expect(f).toContain("Could not read this chart's candles");
    expect(f).toContain('Could not read the Desk list');
    expect(f).toContain('Last good data: 10:58 IST');
    expect(f).not.toMatch(/HTTP|503|TimeoutError|Chart unavailable/);
    const calls = take();
    calls.find(p => p.what === "this chart's candles").onRetry();
    expect(onRefresh).toHaveBeenCalledTimes(1);
    expect(listRetry).not.toHaveBeenCalled();
    calls.find(p => p.what === 'the Desk list').onRetry();
    expect(listRetry).toHaveBeenCalledTimes(1);
    expect(onRefresh).toHaveBeenCalledTimes(1);
  });

  it('PairedChart: a pane whose read failed, and a handed-in pane whose read failed, each retry their own read', async () => {
    const pair = resolvePair({symbol: 'NIFTY26N0324000CE', exchange: 'NFO', kind: 'OPTION', underlying: 'NIFTY', label: 'NIFTY 3 Nov 24000 CE'});
    const u = pair.underlying;
    const quickRetry = vi.fn();
    take();
    const {html, client} = render(<PairedChart pair={pair} range="1D" timeframe="5minute" nowMs={NOW} staleSeconds={60}
      panes={{contract: {key: 'k', closed: [], candles: [], lines: [], emptyText: '',
        error: {what: 'today’s 5-minute candles', lastGood: AT, onRetry: quickRetry, detail: RAW}}}} />,
    c => failed(c, ['paired-pane-history', u.symbol, u.exchange, '1D', '5minute']));
    const f = face(html);
    expect(f).toContain(`Could not read the ${u.label} candles`);
    expect(f).toContain('Could not read today’s 5-minute candles');
    expect(f).not.toMatch(/HTTP|503|TimeoutError|chart unavailable/i);
    const calls = take();
    reads.length = 0;
    await calls.find(p => p.what === `the ${u.label} candles`).onRetry();
    expect(reads).toHaveLength(1);
    expect(reads[0]).toMatch(/candles\/history\?.*NIFTY/);
    expect(quickRetry).not.toHaveBeenCalled();
    calls.find(p => p.what === 'today’s 5-minute candles').onRetry();
    expect(quickRetry).toHaveBeenCalledTimes(1);
    client.clear();
  });

  it('the option-alert workspace: a failed entry-alert read names no route and retries that read only', async () => {
    const url = `${orchestratorBaseUrl()}/history/latest?limit=50`;
    take();
    const {html, client} = render(<OptionAlertWorkspace />, c => failed(c, ['react-desk', 'review', 'entries', url]));
    const f = face(html);
    expect(f).toContain("Could not read today's entry alerts");
    expect(f).not.toMatch(/GET|\/history|HTTP|503/);
    reads.length = 0;
    await take().find(p => p.what === "today's entry alerts").onRetry();
    expect(reads).toEqual([url]);
    client.clear();
  });
});
