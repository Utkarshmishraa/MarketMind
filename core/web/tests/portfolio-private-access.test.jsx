// Portfolio amounts stay hidden during server rendering and appear after localhost or private Tailscale is confirmed.
import { describe, expect, it, vi } from 'vitest';
import fs from 'node:fs';
import path from 'node:path';
import { renderToStaticMarkup } from 'react-dom/server';

// An explicit mock: a Proxy would also answer `then` and make the module look like a promise.
vi.mock('@/lib/api-client', () => ({
  getPortfolioInsights: async () => ({}), getLivePrices: async () => ({ prices: [] }), getKiteConnection: async () => ({}),
  getKiteHoldingsResult: async () => ({}), subscribeLivePricesStream: () => ({ close() {} }),
}));
vi.mock('next/dynamic', () => ({ default: () => () => null }));
const { HoldingsSummary, HoldingsTable, KiteHoldingsTable, rupeeFormatter } = await import('../components/portfolio/PortfolioPage.jsx');

const ROWS = [
  { id: 'a', instrument: 'SIMA', qty: 12, avgCost: 1500, ltp: 1650, invested: 18000, curVal: 19800, pnl: 1800, netChg: 10, dayChg: 1.25 },
  { id: 'b', instrument: 'SIMB', qty: 40, avgCost: 250, ltp: 240, invested: 10000, curVal: 9600, pnl: -400, netChg: -4, dayChg: -0.5 },
];
const SUMMARY = { totalInvested: 28000, totalCurVal: 29400, totalPnl: 1400, totalPnlPct: 5, dayGain: 199.5, winners: 1, losers: 1 };

function view(showRupees) {
  return renderToStaticMarkup(
    <>
      <HoldingsSummary summary={SUMMARY} showRupees={showRupees} />
      <HoldingsTable rows={ROWS} showRupees={showRupees} sortBy="pnl" sortDir="desc" onSort={() => {}} />
    </>,
  );
}

describe('Portfolio currency access', () => {
  it('untrusted initial view masks currency amounts while preserving quantity and percentage', () => {
    const html = view(false);
    expect(html).not.toContain('₹');
    for (const header of ['AVG COST', '>LTP', 'INVESTED', 'CUR. VAL', 'CURRENT VALUE']) expect(html).not.toContain(header);
    expect(html).toContain('>12<');            // quantities
    expect(html).toContain('>40<');
    expect(html).toContain('+10.00%');         // net change %
    expect(html).toContain('−0.50%');          // day change %
    expect(html).toContain('+5.00%');          // total P&L as %
  });

  it('trusted app view shows the full rupee values', () => {
    const html = view(true);
    expect(html).toContain('₹1,500.00');       // avg cost
    expect(html).toContain('₹1,650.00');       // LTP
    expect(html).toContain('₹18,000.00');      // invested
    expect(html).toContain('₹19,800.00');      // current value
    expect(html).toContain('+₹1,800.00');      // P&L
    expect(html).toContain('₹28,000.00');      // summary invested
    expect(html).toContain('>12<');
  });

  it('the formatter masks rupees until the trusted app host is confirmed', () => {
    expect(rupeeFormatter(false)(1234)).toBe('—');
    expect(rupeeFormatter(true)(1234)).toBe('₹1,234.00');
  });

  it('the page reveals rupees only after the trusted host check and gives the modal no untrusted row', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'portfolio', 'PortfolioPage.jsx'), 'utf8');
    expect(src).toContain('const showRupees = useTrustedAppAccess();');
    expect(src).toContain('holdingRow={showRupees ? analysisTarget.row : null}');
    expect(src).toContain('showRupees={showRupees}');
  });
});

describe('T-537 Kite holdings', () => {
  const KITE_ROWS = [{symbol: 'RELIANCE', quantity: 1, avgPrice: 1200, ltp: 1250, pnl: 50, dayChangePct: 0.8, exchange: 'NSE'}];

  it('shows a Kite holding row separately from imported rows and labels its source', () => {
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
