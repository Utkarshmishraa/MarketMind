// T-2959 (T-2767 remainder): Trades › Holdings shows the holdings' expected change at the GIFT NIFTY implied open, the
// Tracker's estimate (trades.at_open holdings_at_open: shares x last price x the stock's gap beta, RESEARCH), read by
// the Trades page's own readers (openWords, atOpenText, atOpenBookTitle). No estimate: no line. Rupees only on this PC.
// Fails on the old code (no line, no read). SIMULATED block, fixed values.
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {QUERY_KEYS} from '../hooks/query-core';

vi.mock('@/lib/api-client', () => ({
  backendFetch: vi.fn(), getKiteConnection: vi.fn(), getKiteHoldingsResult: vi.fn(), getMarketNews: vi.fn(), getHoldingsAtOpen: vi.fn(),
}));
vi.mock('@/components/ui', async () => {
  const ui = await vi.importActual('@/components/ui');
  return {...ui, PageLayout: ({cards = []}) => <div>{cards.map(c => <section key={c.id} data-card={c.id}><h3>{c.title}</h3>{c.body}</section>)}</div>};
});

const {default: PortfolioPage} = await import('../components/portfolio/PortfolioPage.jsx');
const {holdingsAtOpenLine} = await import('../components/portfolio/holdings-cards.jsx');

const BLOCK = {status: 'OK', label: 'RESEARCH', implied_gap_pct: 0.6, range_pct: [0.3, 0.9], rupees: 1234.5,
  range_rupees: [600, 1900], legs_valued: 2, legs_not_valued: 1, legs_assumed_beta: 1, advisory: 'advisory only, never an order',
  holdings: [{symbol: 'M&M', rupees: 1222.5, beta: 1.14}, {symbol: 'ZZ', rupees: 12, assumption: 'assumed'}, {symbol: 'NP', unavailable: 'no last price'}]};
const KITE = [{symbol: 'M&M', exchange: 'NSE', quantity: 10, avgPrice: 2800, ltp: 3000, pnl: 2000, dayChangePct: 0.5}];

function render(atOpen) {
  const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
  client.setQueryData(QUERY_KEYS.portfolioKiteConnection, {connected: true});
  client.setQueryData(QUERY_KEYS.portfolioKiteHoldings, {ok: true, status: 200, rows: KITE, syncedAt: '2026-11-05T20:00:00+05:30'});
  if (atOpen !== undefined) client.setQueryData(QUERY_KEYS.portfolioAtOpen, atOpen);
  const html = renderToStaticMarkup(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
  client.clear();
  return html;
}

describe('T-2959 Holdings: expected-open line', () => {
  it('on this PC: the implied open and the served total, the sentence names holdings', () => {
    const line = holdingsAtOpenLine(BLOCK, {showRupees: true});
    expect(line.text).toBe('GIFT NIFTY points to an open of ~+0.6%; your holdings ≈ +₹1,235 then (estimate)');   // T-3811: what each number is
    expect(line.tone).toBe('up');
    expect(line.title).toContain('your 2 holdings change by about +₹1,235, likely between +₹600 and +₹1,900');
    expect(line.title).toContain('1 holding could not be valued');
    expect(line.title).not.toMatch(/held leg/);
  });
  it('rupees hidden on a viewer host: the implied open only', () => {
    const line = holdingsAtOpenLine(BLOCK, {showRupees: false});
    expect(line.text).toBe('GIFT NIFTY points to an open of ~+0.6%');
    expect(line.title).not.toMatch(/₹/);
  });
  it('no estimate or no read: no line', () => {
    expect(holdingsAtOpenLine({status: 'UNAVAILABLE', reason: 'GIFT NIFTY not quoted'})).toBeNull();
    expect(holdingsAtOpenLine(null)).toBeNull();
    expect(render(null)).not.toContain('data-testid="holdings-at-open"');
  });
  it('the Holdings page draws the line in the Kite holdings card, labelled RESEARCH', () => {
    const html = render(BLOCK);
    expect(html).toMatch(/data-testid="holdings-at-open"[^>]*>GIFT NIFTY points to an open of ~\+0\.6%/);
    expect(html).toContain('RESEARCH');
  });
});
