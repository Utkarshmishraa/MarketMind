import {describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {QUERY_KEYS} from '../hooks/query-core';

vi.mock('@/lib/api-client', () => ({
  backendFetch: vi.fn(),
  getKiteConnection: vi.fn(),
  getKiteHoldingsResult: vi.fn(),
  getMarketNews: vi.fn(),
}));

const {default: PortfolioPage} = await import('../components/portfolio/PortfolioPage.jsx');

const render = client => renderToStaticMarkup(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
const KITE = [
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
  {symbol: 'INFY', exchange: 'NSE', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
];

describe('Portfolio page hook rendering', () => {
  it('renders the loading state from the React Query holdings hook', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = render(client);
    // T-1402: Trades › Holdings on the template: the KPIs say "…" until their reads answer (the cards draw after mount)
    expect(html).toContain('data-testid="portfolio-page"');
    expect(html).toContain('data-kpi="needs"');   // T-2507 C: Holdings value, Today, Total P&L, Needs a look
    expect(html).not.toMatch(/data-kpi="(cash|imported)"/);
    expect(html).not.toContain('data-kpi-ready');
    expect(html).toContain('Holdings');
    client.clear();
  });

  // T-2590 (owner 1 Nov 2026): Kite holdings show by themselves; the manual-holdings import and its list are deleted.
  it('renders the Kite holdings with no import control, imported list, insights or summary card', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
    client.setQueryData(QUERY_KEYS.portfolioKiteConnection, {connected: true});
    client.setQueryData(QUERY_KEYS.portfolioKiteHoldings, {ok: true, status: 200, rows: KITE, syncedAt: '2026-10-30T10:00:00+05:30'});
    const html = render(client);
    expect(html).toContain('data-testid="kite-holdings-table"');
    expect(html).toContain('RELIANCE');
    expect(html).toContain('INFY');
    expect(html).not.toContain('portfolio-cards-loading');
    expect(html).not.toContain('type="file"');
    expect(html).not.toMatch(/Import holdings|Upload CSV|Imported list|imported holdings|Run Insights|Add Stock|Portfolio summary/i);
    expect(html).not.toMatch(/data-card="(imported|insights|summary)"/);
    client.clear();
  });

  it('reads no manual-holdings route', () => {
    for (const rel of ['../components/portfolio/PortfolioPage.jsx', '../hooks/usePortfolio.ts', '../lib/api-client.js']) {
      const src = readFileSync(new URL(rel, import.meta.url), 'utf8');
      expect(src, rel).not.toMatch(/holdings\/manual|holdings\/import|ManualHoldings|importHoldingsManual|portfolio\/insights/);
    }
  });
});
