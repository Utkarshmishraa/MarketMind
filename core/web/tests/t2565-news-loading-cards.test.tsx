// @vitest-environment node
// T-2565 (owner 31 Oct): while the News feed's first read is pending every card shows its title and the shared loading
// skeleton, never a blank page. newsCardPlan(status loading) returned no card, so the first paint (the News page is
// server-rendered) was an empty grid. Fails on the old code: no card is drawn. Pending query fixture (no read answers),
// the first render. Behaviour only, no pixels.
import {describe, expect, it, vi} from 'vitest';
import {renderToString} from 'react-dom/server';
import {QueryClient, QueryClientProvider} from '@tanstack/react-query';
import NewsBoard from '../components/ai/news/NewsBoard';
import {PENDING_NEWS_CARDS} from '../components/ai/news/news-screens';
import {expectPendingCards} from './support/card-skeleton.js';

vi.mock('../lib/get-json.js', () => ({getJson: () => new Promise(() => {})}));

describe('T-2565 News cards while the feed read is pending', () => {
  it('Your trades and holdings, Watchlist and ideas, Market-wide and Other stocks, each titled and loading', () => {
    const client = new QueryClient({defaultOptions: {queries: {retry: false}}});
    const html = renderToString(<QueryClientProvider client={client}><NewsBoard tab="india" /></QueryClientProvider>);
    const cards = expectPendingCards(html, PENDING_NEWS_CARDS.map((p) => p.id));
    expect(cards.map((c) => c.title)).toEqual(['Your trades and holdings', 'Watchlist and ideas', 'Market-wide', 'Other stocks']);
    client.clear();
  });
});
