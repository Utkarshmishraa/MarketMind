// T-2590 (owner 1 Nov 2026): Trades › Holdings shows the Kite holdings by themselves; the manual-holdings import, its
// imported list and the Insights and Portfolio summary cards that read only that list are deleted. Fails on the old code
// (the page drew the Imported list, Insights and Portfolio summary cards with the CSV / Excel upload and Add Stock).
import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {QUERY_KEYS} from '../hooks/query-core';

vi.mock('@/lib/api-client', () => ({
  backendFetch: vi.fn(), getKiteConnection: vi.fn(), getKiteHoldingsResult: vi.fn(), getMarketNews: vi.fn(),
}));
// The card grid draws its cards only after it measures the screen; here every card is drawn as it is handed over.
vi.mock('@/components/ui', async () => {
  const ui = await vi.importActual('@/components/ui');
  return {...ui, PageLayout: ({cards = []}) => <div>{cards.map(c => <section key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.body}</section>)}</div>};
});

const {default: PortfolioPage} = await import('../components/portfolio/PortfolioPage.jsx');

const KITE = [
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
  {symbol: 'INFY', exchange: 'NSE', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
];

function render() {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  client.setQueryData(QUERY_KEYS.portfolioKiteConnection, {connected: true});
  client.setQueryData(QUERY_KEYS.portfolioKiteHoldings, {ok: true, status: 200, rows: KITE, syncedAt: '2026-10-30T10:00:00+05:30'});
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
  client.clear();
  return html;
}

describe('T-2590 Trades › Holdings: Kite holdings only', () => {
  it('renders the Kite holdings table', () => {
    const html = render();
    expect(html).toContain('data-card="kite"');
    expect(html).toContain('data-testid="kite-holdings-table"');
    expect(html).toContain('RELIANCE');
    expect(html).toContain('INFY');
    expect(html).not.toContain('portfolio-cards-loading');
  });

  it('draws no import control, imported list, Insights or Portfolio summary card', () => {
    const html = render();
    expect(html).not.toContain('type="file"');
    expect(html).not.toMatch(/data-card="(imported|insights|summary)"/);
    expect(html).not.toMatch(/Import holdings|Upload CSV|Imported list|imported holdings|Run Insights|Add Stock|Portfolio summary/i);
  });

  it('reads no manual-holdings or insights route', () => {
    for (const rel of ['../components/portfolio/PortfolioPage.jsx', '../hooks/usePortfolio.ts', '../lib/api-client.js']) {
      const src = readFileSync(new URL(rel, import.meta.url), 'utf8');
      expect(src, rel).not.toMatch(/holdings\/manual|holdings\/import|Manual[H]oldings|importHoldings[M]anual|portfolio\/insights/);
    }
  });
});
