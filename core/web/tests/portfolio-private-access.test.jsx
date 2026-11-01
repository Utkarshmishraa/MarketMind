// Portfolio amounts stay hidden during server rendering and appear after localhost or private Tailscale is confirmed.
import { describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';

// An explicit mock: a Proxy would also answer `then` and make the module look like a promise.
vi.mock('@/lib/api-client', () => ({
  getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({}),
}));
const { KiteHoldingsTable } = await import('../components/portfolio/PortfolioPage.jsx');

describe('Portfolio currency access', () => {
  it('the page reveals rupees only after the trusted host check', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'portfolio', 'PortfolioPage.jsx'), 'utf8');
    expect(src).toContain('const showRupees = useTrustedAppAccess();');
    expect(src).toContain('showRupees={showRupees}');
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
