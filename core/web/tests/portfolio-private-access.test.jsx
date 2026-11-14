// Portfolio amounts stay hidden during server rendering and appear after localhost or private Tailscale is confirmed.
// T-3380: checked on the rendered page with the trusted-host answer mocked (it was a regex over the page's source).
import { describe, expect, it, vi } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { QUERY_KEYS } from '../hooks/query-core';

const ACCESS = vi.hoisted(() => ({ trusted: null }));
// An explicit mock: a Proxy would also answer `then` and make the module look like a promise.
vi.mock('@/lib/api-client', () => ({
  backendFetch: vi.fn(), getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({}), getMarketNews: vi.fn(),
}));
vi.mock('@/lib/app-access', async (orig) => ({ ...(await orig()), useTrustedAppAccess: () => ACCESS.trusted }));
vi.mock('@/components/ui', async () => {
  const ui = await vi.importActual('@/components/ui');
  return { ...ui, PageLayout: ({ cards = [] }) => <div>{cards.map(c => <section key={c.id} data-card={c.id}>{c.body}</section>)}</div> };
});
const { default: PortfolioPage, KiteHoldingsTable } = await import('../components/portfolio/PortfolioPage.jsx');

function page(trusted) {
  ACCESS.trusted = trusted;
  const client = new QueryClient({ defaultOptions: { queries: { retry: false, enabled: false } } });
  client.setQueryData(QUERY_KEYS.portfolioKiteConnection, { connected: true });
  client.setQueryData(QUERY_KEYS.portfolioKiteHoldings, { ok: true, status: 200, syncedAt: '2026-10-30T10:00:00+05:30',
    rows: [{ symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25 }] });
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
  client.clear();
  return html;
}

describe('Portfolio currency access', () => {
  it('the page shows no rupee value until the trusted host check says this browser is local or private', () => {
    for (const trusted of [null, false]) {   // not checked yet (server render) / an untrusted host
      const html = page(trusted);
      expect(html, String(trusted)).toContain('RELIANCE');
      expect(html, String(trusted)).not.toContain('₹');
    }
    const html = page(true);
    expect(html).toContain('₹125.00');
    expect(html).toContain('+₹75.00');
  });
});

describe('T-537 Kite holdings', () => {
  const KITE_ROWS = [{symbol: 'RELIANCE', quantity: 1, avgPrice: 1200, ltp: 1250, pnl: 50, dayChangePct: 0.8, exchange: 'NSE'}];

  it('shows a Kite holding row and labels its source', () => {
    const html = renderToStaticMarkup(<KiteHoldingsTable rows={KITE_ROWS} showRupees />);
    expect(html).toContain('aria-label="Kite holdings from Kite"');
    expect(html).toContain('RELIANCE');
    expect(html).toMatch(/>\s*1 share\s*</);   // T-1604: one share is singular
    expect(html).toContain('₹1,200.00');
    expect(html).toContain('₹1,250.00');
    expect(html).toContain('+₹50.00');
  });

  it('masks Kite currency fields in the untrusted initial view', () => {
    const html = renderToStaticMarkup(<KiteHoldingsTable rows={KITE_ROWS} showRupees={false} />);
    expect(html).not.toContain('₹');
    expect(html).toContain('RELIANCE');
    expect(html).toMatch(/>\s*1 share\s*</);   // T-1604: one share is singular
  });
});
