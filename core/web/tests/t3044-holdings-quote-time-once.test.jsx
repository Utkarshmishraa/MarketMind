// T-3044 (live 6 Nov: "Quote time unavailable" under the LTP of every holding): Kite's holdings read carries no quote time.
// Now the plain truth stands once above the table. Fails on the old code: one line per row, none above. SIMULATED rows, fixed clock.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';

const {NOW} = vi.hoisted(() => ({NOW: Date.parse('2026-11-06T04:30:00Z')}));
vi.mock('../components/ui/use-now', () => ({useNow: () => NOW}));
vi.mock('@/lib/api-client', () => ({getKiteConnection: async () => ({}), getKiteHoldingsResult: async () => ({})}));
const {KiteHoldingsTable} = await import('../components/portfolio/PortfolioPage.jsx');

const ROWS = [{tradingsymbol: 'SIMCO', exchange: 'NSE', quantity: 3, average_price: 100, last_price: 125}, {tradingsymbol: 'SIMTECH', exchange: 'NSE', quantity: 2, average_price: 300, last_price: 310}];
const READ_AT = new Date(NOW - 120_000).toISOString();
const count = (html, what) => html.split(what).length - 1;
const table = props => renderToStaticMarkup(<KiteHoldingsTable rows={ROWS} showRupees checkedAt={READ_AT} {...props} />);

describe('T-3044 the missing quote time is said once', () => {
  it('in session with no time on any row: one line, none on the rows', () => {
    const html = table();
    expect(count(html, 'data-testid="holdings-no-quote-time"')).toBe(1);
    expect(html).toContain('Prices came with no quote time · read 2 min ago');
    expect(html).not.toContain('Quote time unavailable');
    expect(html).not.toContain('data-testid="quote-age"');
  });
  it('off-market each row still says it is the last close; a row with its own time keeps its age', () => {
    const closed = table({closed: true});
    expect(count(closed, 'data-testid="holdings-no-quote-time"')).toBe(0);
    expect(count(closed, 'data-testid="quote-age"')).toBe(2);
    const timed = renderToStaticMarkup(<KiteHoldingsTable rows={[{...ROWS[0], priceAt: READ_AT}, ROWS[1]]} showRupees checkedAt={READ_AT} />);
    expect(count(timed, 'data-testid="holdings-no-quote-time"')).toBe(0);
    expect(timed).toContain('2 min old');
  });
  it('without the rupee columns nothing is said about a price that is not shown', () => {
    expect(table({showRupees: false})).not.toContain('no quote time');
  });
});
