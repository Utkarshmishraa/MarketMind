import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
// T-1402: the Kite holdings card of Trades › Holdings (was the Portfolio aside KiteHoldingsVisual)
import {KiteHoldingsBody as KiteHoldingsVisual} from '../components/portfolio/PortfolioPage.jsx';

describe('T-595 Portfolio Kite visuals', () => {
  const rows = [
    {symbol: 'RELIANCE', quantity: 3, settledQuantity: 2, t1Quantity: 1, pledgedQuantity: 1, avgPrice: 100, ltp: 125, pnl: 50, dayChangePct: 1.25},
    {symbol: 'INFY', quantity: 1, avgPrice: 200, ltp: 180, pnl: -20, dayChangePct: -0.5},
    {symbol: 'UNKNOWN', quantity: 3, avgPrice: null, ltp: null, pnl: null, dayChangePct: null},
  ];
  it('draws Kite-sourced holding tiles and allocation only from reported price and quantity', () => {
    const html = renderToStaticMarkup(<KiteHoldingsVisual rows={rows} broker={{title: 'Kite holdings available (3)', detail: 'Read from Kite'}} showRupees />);
    expect(html).toContain('Kite holdings overview');
    expect(html).toContain('RELIANCE');
    expect(html).toContain('Allocation of 2 Kite holdings with reported market values');
    expect(html).toContain('1 holding(s) excluded: value unavailable');
    expect(html).toContain('data-dir="up"');
    expect(html).toContain('data-dir="down"');
  });
  it('shows total shares, separate T1 and pledged quantities, and the Personal trades owner for new buys', () => {
    const html = renderToStaticMarkup(<KiteHoldingsVisual rows={rows} showRupees={false} />);
    expect(html).toContain('3 shares');
    expect(html).toContain('T1 1');
    expect(html).toContain('pledged 1');
    expect(html).toContain('Bought today (CNC) and F&amp;O positions:');
    expect(html).toContain('Trades › Today');
    expect(html).not.toContain('₹');
  });
  it('keeps rupee values hidden on the LAN while preserving sourced quantities and percentages', () => {
    const html = renderToStaticMarkup(<KiteHoldingsVisual rows={rows} showRupees={false} />);
    expect(html).not.toContain('₹');
    expect(html).toContain('3 shares');
    expect(html).toContain('+1.25%');
    expect(html).toContain('aria-label="Day change +1.25 percent"');
  });
  it('labels missing market values instead of treating them as zero allocation', () => {
    const html = renderToStaticMarkup(<KiteHoldingsVisual rows={[rows[2]]} showRupees />);
    expect(html).toContain('Allocation not available');
    expect(html).toContain('Market value —');
    expect(html).not.toContain('₹0.00');
  });
});
