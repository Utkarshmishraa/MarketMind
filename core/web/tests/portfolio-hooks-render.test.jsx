import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';

vi.mock('next/dynamic', () => ({default: () => () => null}));
vi.mock('@/lib/api-client', () => ({
  backendFetch: vi.fn(),
  getManualHoldings: vi.fn(),
  replaceManualHoldings: vi.fn(),
  getKiteConnection: vi.fn(),
  getKiteHoldingsResult: vi.fn(),
  getPortfolioInsights: vi.fn(),
  getLivePrices: vi.fn(),
}));

const {default: PortfolioPage} = await import('../components/portfolio/PortfolioPage.jsx');

describe('Portfolio page hook rendering', () => {
  it('renders the loading state from the React Query holdings hook', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToStaticMarkup(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
    // T-1402: Trades › Holdings on the template: the KPIs say "…" until their reads answer (the cards draw after mount)
    expect(html).toContain('data-testid="portfolio-page"');
    expect(html).toContain('data-kpi="needs"');   // T-2507 C: Holdings value, Today, Total P&L, Needs a look
    expect(html).not.toMatch(/data-kpi="(cash|imported)"/);
    expect(html).not.toContain('data-kpi-ready');
    expect(html).toContain('Holdings');
    client.clear();
  });
});
