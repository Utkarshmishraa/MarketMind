// @vitest-environment node
// T-2559 (owner 31 Oct): while Trades and Holdings read their data every card shows its title and the shared loading
// skeleton, never a blank box. Trades passed no card while the trades and positions were read (no trade to select);
// Holdings passed one "Holdings" box until Kite and the imported list answered. Fails on the old code: Trades draws no
// card, Holdings draws only the one box. Pending query fixture (every read waits), fixed clock, the first render.
import {describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import {expectPendingCards} from './support/card-skeleton.js';
import {installMiniDom} from './support/mini-dom.js';

vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));
vi.mock('next/navigation', () => ({useSearchParams: () => new URLSearchParams(''), useRouter: () => ({push() {}, replace() {}}), usePathname: () => '/'}));

const EMPTY_LANES = {open: [], carried: [], closedToday: [], earlier: []};

describe('T-2559 Trades and Holdings cards while their reads are pending', () => {
  it('Trades › Today: the trade\'s cards, each with its title and a skeleton, while trades and positions are read', async () => {
    vi.spyOn(Date, 'now').mockReturnValue(Date.parse('2026-10-23T06:33:00Z'));
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const {PENDING_TRADE_CARDS} = await import('../components/personal/TradeFile.jsx');
    const html = renderToString(<PersonalTradesView loading lanes={EMPTY_LANES} range={{from: '2026-10-23', to: '2026-10-23'}} selectedId={null}
      viewed={new Set()} errors={{}} strip={{}} ctx={{now: Date.now(), config: {}}} />);
    const cards = expectPendingCards(html, PENDING_TRADE_CARDS.map(([id]) => id));
    expect(cards.map(c => c.title)).toEqual(PENDING_TRADE_CARDS.map(([, title]) => title));
  });

  it('Trades › Today: once read with no trade, no card is drawn (the list says why), so the skeleton is not a fake trade', async () => {
    const {PersonalTradesView} = await import('../components/personal/PersonalTrades.jsx');
    const html = renderToString(<PersonalTradesView loading={false} lanes={EMPTY_LANES} range={{from: '2026-10-23', to: '2026-10-23'}} selectedId={null}
      viewed={new Set()} errors={{}} strip={{}} ctx={{now: Date.now(), config: {}}} />);
    expect(html).not.toContain('<article');
  });

  it('Holdings: Kite holdings, Portfolio summary, Imported list and Insights, each loading, until Kite and the list answer', async () => {
    installMiniDom();
    vi.spyOn(console, 'error').mockImplementation(() => {});   // React's server-render layout-effect notes (a window exists here)
    Object.assign(globalThis, {innerWidth: 1366, innerHeight: 768,
      location: {search: '', pathname: '/portfolio', hostname: '127.0.0.1', origin: 'http://127.0.0.1:4000', href: 'http://127.0.0.1:4000/portfolio'}});
    const {default: PortfolioPage} = await import('../components/portfolio/PortfolioPage.jsx');
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToString(<QueryClientProvider client={client}><PortfolioPage /></QueryClientProvider>);
    const cards = expectPendingCards(html, ['kite', 'summary', 'imported', 'insights']);
    expect(cards.map(c => c.title)).toEqual(['Kite holdings', 'Portfolio summary', 'Imported list', 'Insights']);
    expect(html).not.toContain('portfolio-cards-loading');   // the one "Holdings" box is gone
    client.clear();
  });
});
