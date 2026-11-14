// T-2507 C (design 8.2 Trades > Holdings): four tiles (Holdings value, Today, Total P&L, Needs a look); cash leaves the
// page (the Desk's Size card owns it) and the imported list is its own card, not a tile. The Needs a look card writes its
// rule on its face.
import {describe, expect, it, vi} from 'vitest';
import QuoteAge from '../components/portfolio/QuoteAge';
import {renderToStaticMarkup} from 'react-dom/server';
import {holdingsKpis, kiteFigures} from '../components/portfolio/holdings-template.jsx';
import {buildHoldingsView, NEEDS_A_LOOK_RULE} from '../components/portfolio/holdings-view.js';
import {holdingsViewCards} from '../components/portfolio/holdings-cards.jsx';

vi.mock('@/lib/api-client', () => ({getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({})}));
const {KiteHoldingsTable} = await import('../components/portfolio/PortfolioPage.jsx');

const ROWS = [
  {symbol: 'SHIPWAVES', exchange: 'BSE', quantity: 20000, avgPrice: 12, ltp: 3.1, pnl: -178000, dayChangePct: -2},
  {symbol: 'RELIANCE', exchange: 'NSE', quantity: 3, avgPrice: 100, ltp: 125, pnl: 75, dayChangePct: 1.25},
];

describe('Trades > Holdings KPIs', () => {
  it('shows Holdings value, Today, Total P&L and Needs a look; no Cash, no Imported list', () => {
    const view = buildHoldingsView({rows: ROWS, stories: [], closed: false});
    const k = holdingsKpis({kite: kiteFigures(ROWS), kiteAt: '2026-10-30T10:00:00+05:30', needsLook: view.actNow.length, showRupees: true, closed: false});
    expect(k.map(t => t.label)).toEqual(['Holdings value', 'Today', 'Total P&L', 'Needs a look']);
    expect(k.map(t => t.id)).not.toContain('cash');
    expect(k.find(t => t.id === 'needs')).toMatchObject({value: '1', change: NEEDS_A_LOOK_RULE, numeric: 1});
    expect(k[0].change).toBe('2 stocks');
  });
  it('writes the rule on the Needs a look card', () => {
    const view = buildHoldingsView({rows: ROWS, stories: [], closed: false});
    const card = holdingsViewCards(view, {showRupees: true}).find(c => c.id === 'act-now');
    expect(card.title).toBe('Needs a look');
    expect(renderToStaticMarkup(card.body)).toContain('Down today and below your buy price');
  });
});

// T-2307 (moved from the Playwright spec t1604-holdings-fit.spec.ts, "Kite holding price shows its close basis and
// timestamp"): a holding priced at a close says that basis and its IST time, and the Kite table passes both on.
describe('Kite holding price basis', () => {
  it('a close-priced holding reads "close 23 Oct, 15:59"', () => {
    const html = renderToStaticMarkup(<QuoteAge basis="close" asOf="2026-10-23T10:29:00Z" checkedAt="2026-10-23T11:00:00Z" />);
    expect(html).toMatch(/data-testid="quote-age"[^>]*>close 23 Oct, 15:59</);
  });
  it('the Kite holdings table gives each row its price basis and time', () => {
    // T-3380: on the drawn table (it was a regex over the page's JSX); both field spellings the broker sends
    for (const row of [{priceBasis: 'close', priceAsOf: '2026-10-23T10:29:00Z'}, {price_basis: 'close', price_as_of: '2026-10-23T10:29:00Z'}]) {
      const html = renderToStaticMarkup(<KiteHoldingsTable rows={[{...ROWS[1], ...row}]} showRupees checkedAt="2026-10-23T11:00:00Z" closed />);
      expect(html).toMatch(/data-testid="quote-age"[^>]*>close 23 Oct, 15:59</);
    }
  });
});
