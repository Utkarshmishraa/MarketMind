// D-31 (user 9 Oct 2026): over home Wi-Fi (LAN/phone) the Portfolio page shows % and quantity only until HTTPS; rupee
// values are shown on the desk PC only. SIMULATED holdings.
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
const { HoldingsSummary, HoldingsTable, KiteHoldingsTable, LAN_RUPEE_NOTE, rupeeFormatter } = await import('../components/portfolio/PortfolioPage.jsx');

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

describe('D-31 portfolio over the LAN', () => {
  it('LAN: no rupee amounts, the note is shown, quantity and % stay', () => {
    const html = view(false);
    expect(html).not.toContain('₹');
    expect(html).toContain(LAN_RUPEE_NOTE);
    expect(LAN_RUPEE_NOTE).toBe('Rupee values are shown on the desk PC only (home Wi-Fi is not encrypted)');
    for (const header of ['AVG COST', '>LTP', 'INVESTED', 'CUR. VAL', 'CURRENT VALUE']) expect(html).not.toContain(header);
    expect(html).toContain('>12<');            // quantities
    expect(html).toContain('>40<');
    expect(html).toContain('+10.00%');         // net change %
    expect(html).toContain('-0.50%');          // day change %
    expect(html).toContain('+5.00%');          // total P&L as %
  });

  it('this PC: the rupee values are present and the note is not', () => {
    const html = view(true);
    expect(html).not.toContain(LAN_RUPEE_NOTE);
    expect(html).toContain('₹1500.00');        // avg cost
    expect(html).toContain('₹1650.00');        // LTP
    expect(html).toContain('₹18.0K');          // invested
    expect(html).toContain('₹19.8K');          // current value
    expect(html).toContain('+₹1.8K');          // P&L
    expect(html).toContain('₹28.0K');          // summary invested
    expect(html).toContain('>12<');
  });

  it('the formatter masks rupees unless on this PC', () => {
    expect(rupeeFormatter(false)(1234)).toBe('—');
    expect(rupeeFormatter(true)(1234)).toBe('₹1.2K');
  });

  it('the page decides by useOnThisPc, hides rupees until mounted, and gives the modal no holding row on the LAN', () => {
    const src = fs.readFileSync(path.join(__dirname, '..', 'components', 'portfolio', 'PortfolioPage.jsx'), 'utf8');
    expect(src).toContain('const showRupees = useOnThisPc() === true;');
    expect(src).toContain('holdingRow={showRupees ? analysisTarget.row : null}');
    expect(src).toContain('showRupees={showRupees}');
  });
});

describe('T-537 Kite holdings', () => {
  const KITE_ROWS = [{symbol: 'RELIANCE', quantity: 1, avgPrice: 1200, ltp: 1250, pnl: 50, dayChangePct: 0.8, exchange: 'NSE'}];

  it('shows a Kite holding row separately from imported rows and labels its source', () => {
    const html = renderToStaticMarkup(<KiteHoldingsTable rows={KITE_ROWS} showRupees />);
    expect(html).toContain('Kite holdings · from Kite');
    expect(html).toContain('RELIANCE');
    expect(html).toContain('>1<');
    expect(html).toContain('₹1200.00');
    expect(html).toContain('₹1250.00');
    expect(html).toContain('+₹50.00');
  });

  it('keeps Kite rupee amounts hidden over the LAN', () => {
    const html = renderToStaticMarkup(<KiteHoldingsTable rows={KITE_ROWS} showRupees={false} />);
    expect(html).not.toContain('₹');
    expect(html).toContain('RELIANCE');
    expect(html).toContain('>1<');
  });
});
