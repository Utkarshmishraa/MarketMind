// T-2547 (owner 31 Oct): every Charts card that can be empty draws the shared EmptyState (components/ui) with what is
// missing, why and when it fills (off-market the session words from the shell's session answer). Covers LiveChartView
// (trade levels, chart high-low, past ideas, the rail lanes and the chart's own no-candles overlay), PairedChart (a pane
// that read no candles and a pane handed in empty), the Contract quick view's level lists and the option-alert
// workspace. Fails on the old code: each drew a bare grey line ("none", "No candles yet.") without the shared state.
// SIMULATED reads, fixed clock (a Saturday).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {EmptySessionContext} from '../components/ui/EmptyState';
import {LiveChartView} from '../components/chart/LiveChartView.jsx';
import PairedChart from '../components/chart/PairedChart.jsx';
import {Levels} from '../components/chart/ContractQuickView.jsx';
import OptionAlertWorkspace from '../components/chart/OptionAlertWorkspace.jsx';
import {deriveChart} from '../components/chart/derive.js';
import {railModel, resolveView} from '../components/chart/model.js';
import {resolvePair} from '../components/chart/pairing.js';
import {CHART_INDICATORS_DEFAULT} from '../components/chart/catalogue.js';
import {LEVEL_GROUPS_DEFAULT} from '../lib/chart-history.js';
import {orchestratorBaseUrl} from '../lib/backend-transport';
import {configContext} from './support/config-context.js';

vi.mock('../components/chart/quick-view-context', async (orig) => ({...(await orig()), useContractQuickView: () => ({open() {}, staleSeconds: 60, closed: true})}));

const NOW = Date.parse('2026-10-31T11:00:00+05:30');   // a Saturday
const CLOSED = {mode: 'CLOSED', as_of: '2026-10-31T11:00:00+05:30', trading_day: false};
const {schedule, calendar, staleSeconds} = configContext();
const config = {schedule, calendar, staleSeconds, rules: {}};
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&quot;/g, '"').replace(/\s+/g, ' ');
const empties = html => [...html.matchAll(/data-testid="empty-state"[^>]*>([\s\S]*?)<\/div><\/div>/g)].map(m => text(m[1]).trim());
function render(node, seed = () => {}) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, gcTime: Infinity, staleTime: Infinity}}});
  seed(client);
  try {
    return renderToStaticMarkup(<QueryClientProvider client={client}><EmptySessionContext.Provider value={CLOSED}>{node}</EmptySessionContext.Provider></QueryClientProvider>);
  } finally { client.clear(); }
}

describe('T-2547 Charts: honest empty states on every card', () => {
  it('LiveChartView: no levels, no closed candle, no idea, an empty rail lane and the no-candles overlay', () => {
    vi.spyOn(Date, 'now').mockReturnValue(NOW);
    const view = resolveView({kind: 'index', symbol: 'NIFTY'}, []);
    const d = deriveChart({payload: {symbol: 'NIFTY', candles: [], source: 'kite', levels: {}, is_index: true}, timeframe: '5minute',
      nowSec: Math.floor(NOW / 1000), config, view, groupsOn: {...LEVEL_GROUPS_DEFAULT}});
    const sections = railModel({desk: [{id: 'desk-active', lane: 'active', title: 'My trades', open: true, empty: 'No open trades.', items: []}]});
    const noop = () => {};
    const html = render(<LiveChartView d={d} view={view} sections={sections} selectedKey="" range="1D" timeframe="5minute" basis="premium"
      indOn={CHART_INDICATORS_DEFAULT} groupsOn={{...LEVEL_GROUPS_DEFAULT}} loading={false} note="" readout="" showTable={false} symbolIdeas={[]} stockValue=""
      onSelect={noop} onStockChange={noop} onStockSubmit={noop} onBasis={noop} onRange={noop} onTimeframe={noop} onRefresh={noop} onFocusLevel={noop}
      onToggleTable={noop} onToggle={noop} chartSlot={<div />} nowMs={NOW} staleSeconds={60} />);
    const e = empties(html);
    expect(e.find(t => t.startsWith('No levels drawn'))).toMatch(/Switch a group on in the Lines menu/);
    expect(e.find(t => t.startsWith('No closed candles yet'))).toMatch(/first candle of this chart closes\. Market closed/);
    expect(e.find(t => t.startsWith('No idea on this symbol today'))).toMatch(/when the Desk raises one.*Market closed/);
    expect(e.find(t => t.startsWith('No open trades.'))).toMatch(/as Kite reports them/);
    expect(html).toMatch(/data-testid="live-chart-empty"[^>]*><div[^>]*data-testid="empty-state"/);
    expect(e.find(t => /^No candles: the market is closed at the weekend/.test(t))).toMatch(/Next session/);
  });

  it('PairedChart: a pane that read no candles and a handed-in empty pane both say why and when', () => {
    const pair = resolvePair({symbol: 'NIFTY26N0324000CE', exchange: 'NFO', kind: 'OPTION', underlying: 'NIFTY', label: 'NIFTY 3 Nov 24000 CE'});
    expect(pair.mode).toBe('pair');
    const u = pair.underlying;
    const html = render(<PairedChart pair={pair} range="1D" timeframe="5minute" nowMs={NOW} staleSeconds={60} marketClosed
      panes={{contract: {key: 'k', closed: [], candles: [], lines: [], emptyText: '',
        empty: {title: 'No candles today yet', reason: 'A 5-minute candle shows once this contract trades.', today: true}}}} />,
    client => client.setQueryData(['paired-pane-history', u.symbol, u.exchange, '1D', '5minute'],
      {key: `${u.symbol}|${u.exchange || ''}|1D|5minute`, candles: [], levels: null, index: true, error: '', source: 'kite'}));
    const e = empties(html);
    expect(e.find(t => t.startsWith('No candles in this range'))).toMatch(/Pick a longer range.*Market closed/);
    expect(e.find(t => t.startsWith('No candles today yet'))).toMatch(/once this contract trades\. Market closed/);
  });

  it('the Contract quick view: no rule levels and no levels of yours say how they fill (never a bare "none")', () => {
    const html = render(<Levels levels={{lines: [], notes: []}} />);
    const e = empties(html);
    expect(e[0]).toMatch(/^No rule levels .*when an idea on this contract has them/);
    expect(e[1]).toMatch(/^No levels of yours .*set them in Trades/);
    expect(text(html)).not.toMatch(/\bnone\b/);
  });

  it('the option-alert workspace: no entry alert today is the shared empty state with the session words', () => {
    const url = `${orchestratorBaseUrl()}/history/latest?limit=50`;
    const html = render(<OptionAlertWorkspace />, client => client.setQueryData(['react-desk', 'review', 'entries', url], {items: []}));
    expect(empties(html)[0]).toMatch(/^No entry alert yet today .*as a reference\. Market closed/);
  });
});
