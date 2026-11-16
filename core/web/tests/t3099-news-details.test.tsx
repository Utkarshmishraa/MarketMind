// @vitest-environment node
// T-3099 (owner 6 Nov 2026: "news page feels empty and duplicate and not getting full details"): the page asks the server for
// its own tab's stories, opens with two pages, no longer hides stories naming no stock, draws one row for one story, and a
// story opens in full: its text or a plain note that only the headline was captured, every outlet, when it was captured.
// Fixture stories (SIMULATED), fixed clock.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {renderToStaticMarkup} from 'react-dom/server';
import {DrawerProvider} from '../components/ui/Drawer';
import {capturedText, countLine, FIRST_OFFSETS, FIRST_PAGE_SIZE, mapFeed, mapStory, NEWS_PAGE_SIZE, pageLimit} from '../components/ai/news/model';
import {groupBySymbol} from '../components/ai/news/priority';
import {ROWS_IN_CARD} from '../components/ai/news/news-screens';
import {HEADLINE_ONLY_NOTE, StoryFull, StoryRows} from '../components/ai/news/NewsBoard';
import {getMarketNews} from '../lib/api-client';
import {newsQuery} from '../hooks/useNews';

const NOW = Date.parse('2026-11-06T11:20:00Z');
const story = (id: string, extra = {}) => mapStory({id, title: `Story ${id}`, url: `https://x.test/${id}`, publishedAt: '2026-11-06T08:00:00Z',
  tickers: [], region: 'IN', ...extra} as any, NOW);
const inDrawer = (node: any) => renderToStaticMarkup(<DrawerProvider>{node}</DrawerProvider>);

afterEach(() => vi.unstubAllGlobals());

describe('T-3099 full details', () => {
  const grouped = story('a', {description: 'The order on dues.', publisher: 'Mint', ingestedAt: '2026-11-06T08:35:00Z', firstReportedAt: '2026-11-06T06:00:00Z',
    reportCount: 14, verification: {sourceCount: 3},
    reports: [{id: 'r1', title: 'Report one', publisher: 'Mint', url: 'https://x.test/1', publishedAt: '2026-11-06T08:00:00Z', summary: 'The order on dues.'},
      {id: 'r2', title: 'Report two', publisher: 'BW', url: 'javascript:alert(1)', publishedAt: '', summary: 'Its own text.'}]});

  it('a story with text shows it, every outlet with its link, and when it was captured', () => {
    const html = inDrawer(<StoryFull story={grouped} />);
    expect(html).toContain('From the source:');
    expect(html).toContain('The order on dues.');
    expect(html).not.toContain(HEADLINE_ONLY_NOTE);
    expect(html.match(/data-testid="news-report"/g)).toHaveLength(2);
    expect(html).toContain('https://x.test/1');
    expect(html).toContain('Its own text.');
    expect(html).not.toContain('javascript:');   // the one outside-link rule
    expect(html).toContain('12 more reports of this story are stored.');
    expect(html).toContain('First reported');
    expect(html).toContain('after it was published.');
  });
  it('a headline alone says so, in place of a made-up sentence', () => {
    for (const description of ['', 'No summary provided by source.']) {
      const only = story('b', {description});
      expect(only.headlineOnly).toBe(true);
      const html = inDrawer(<StoryFull story={only} />);
      expect(html).toContain(HEADLINE_ONLY_NOTE);
      expect(html).not.toContain('From the source:');
      expect(html).toContain('Read the original');
    }
  });
  it('the capture age is honest', () => {
    expect(capturedText('2026-11-06T08:35:00Z', '2026-11-06T08:00:00Z')).toMatch(/^Captured .* IST, 35 min after it was published\.$/);
    expect(capturedText('2026-11-06T11:00:00Z', '2026-11-06T08:00:00Z')).toMatch(/, 3 h after it was published\.$/);
    expect(capturedText('2026-11-06T08:35:00Z', '')).toMatch(/^Captured .* IST\.$/);
    expect(capturedText(null, '2026-11-06T08:00:00Z')).toBe('');
  });
  it('a row shows the story text and how many outlets carry it', () => {
    const html = inDrawer(<StoryRows stories={[grouped, story('c')]} now={NOW} />);
    expect(html.match(/data-testid="news-lede"/g)).toHaveLength(1);
    expect(html).toContain('3 outlets');
    expect(html.match(/data-testid="news-outlets"/g)).toHaveLength(1);
  });
});

describe('T-3099 one story, one row; what matters first', () => {
  it('a story naming many stocks is one row: under each stock of yours, else under its first stock', () => {
    const wrap = story('wrap', {tickers: ['M&M', 'ICICIBANK', 'EICHERMOT']});
    const free = groupBySymbol([wrap]);
    expect(free.other.map((r) => r.symbol)).toEqual(['M&M']);
    const held = groupBySymbol([wrap], {holdings: ['ICICIBANK'], ideas: ['EICHERMOT']});
    expect([held.mine.map((r) => r.symbol), held.watch.map((r) => r.symbol), held.other.map((r) => r.symbol)]).toEqual([['ICICIBANK'], ['EICHERMOT'], []]);
  });
  it('market-wide: what many outlets carry comes first, then a channel into India, then the newest', () => {
    const wide = story('wide', {publishedAt: '2026-11-06T01:00:00Z', verification: {sourceCount: 3}});
    const india = story('india', {publishedAt: '2026-11-06T02:00:00Z', indiaImpact: [{channel: 'rates', interpretation: 'x'}]});
    const fresh = story('fresh', {publishedAt: '2026-11-06T09:00:00Z', verification: {sourceCount: 2}});
    expect(groupBySymbol([fresh, india, wide]).market.map((s) => s.title)).toEqual(['Story wide', 'Story india', 'Story fresh']);
  });
});

describe('T-3099 more stories', () => {
  it('asks the server for this tab, link and symbol, so a page is a page of what is shown', async () => {
    const fetchMock = vi.fn(async () => new Response('{"items":[]}', {status: 200}));
    vi.stubGlobal('fetch', fetchMock);
    await getMarketNews({region: 'IN', linkedOnly: true, about: 'SBIN'});
    const query = new URL(String((fetchMock.mock.calls[0] as unknown[])[0]), 'http://x').searchParams;
    expect([query.get('region'), query.get('include_us_macro'), query.get('linked_only'), query.get('about')]).toEqual(['IN', 'false', 'true', 'SBIN']);
    await getMarketNews({});   // the Dashboard's and Portfolio's read is what it was
    const plain = new URL(String((fetchMock.mock.calls[1] as unknown[])[0]), 'http://x').searchParams;
    expect([plain.get('region'), plain.get('include_us_macro'), plain.has('linked_only'), plain.has('about')]).toEqual(['ALL', 'true', false, false]);
    await getMarketNews({limit: FIRST_PAGE_SIZE});   // T-3268: the News page's one first read asks for 120 (the server pages AI)
    expect(new URL(String((fetchMock.mock.calls[2] as unknown[])[0]), 'http://x').searchParams.get('limit')).toBe('120');
  });
  it('each tab and filter has its own cache key; the plain read keeps the shared key', () => {
    expect(newsQuery({region: 'IN'}).queryKey).not.toEqual(newsQuery({region: 'WORLD'}).queryKey);
    expect(newsQuery({linkedOnly: true}).queryKey).not.toEqual(newsQuery({}).queryKey);
    expect(newsQuery({}).queryKey).toEqual(['news', {windowHours: 72, offset: 0, limit: 60}]);
  });
  it('the page opens with ONE read of two pages, a fuller card, and every story, not only the linked ones', () => {
    // T-3268: it read its list twice (offset 0 and 60) on every load; now one read of 120, then pages of 60
    expect(FIRST_OFFSETS).toEqual([0]);
    expect([pageLimit(0), pageLimit(FIRST_PAGE_SIZE)]).toEqual([2 * NEWS_PAGE_SIZE, NEWS_PAGE_SIZE]);
    expect(ROWS_IN_CARD).toBeGreaterThan(6);
  });
  it('the page opens on every story on both tabs: the linked-only box (India only) starts clear and the first read asks for all', async () => {
    // T-3380: on the drawn board and its first read (it was a text match over NewsBoard's useState line)
    const {default: NewsBoard} = await import('../components/ai/news/NewsBoard');
    const {QueryClient, QueryClientProvider} = await import('@tanstack/react-query');
    for (const tab of ['india', 'world'] as const) {
      const client = new QueryClient({defaultOptions: {queries: {retry: false, enabled: false}}});
      const html = renderToStaticMarkup(<QueryClientProvider client={client}><DrawerProvider><NewsBoard tab={tab} /></DrawerProvider></QueryClientProvider>);
      const box = html.match(/<input type="checkbox" aria-label="Only stories linked to Indian stocks"[^>]*>/)?.[0];
      // UI WP-2 (spec N2): News › World has no NSE-linked box (it is India's); its read still asks for every story
      if (tab === 'world') expect(box, tab).toBeUndefined(); else expect(box, tab).toBeTruthy();
      if (box) expect(box, tab).not.toContain('checked');
      const keys = client.getQueryCache().getAll().map(q => q.queryKey).filter(k => k[0] === 'news');
      expect(keys.length, tab).toBeGreaterThan(0);
      for (const k of keys) expect(JSON.stringify(k), tab).not.toContain('"linkedOnly":true');
      client.clear();
    }
  });
  it('the count says what is drawn of what exists, the reports behind it and what was left out', () => {
    expect(countLine({matching: 120, loaded: 120, total: 1604, reportsTotal: 1816, hiddenNotNews: 150}))
      .toBe('120 shown · 120 of 1604 stories loaded from 1816 reports · 150 non-market pages left out');
    expect(countLine({matching: 2, loaded: 2, total: 2, reportsTotal: 2, hiddenNotNews: 0})).toBe('2 shown · 2 of 2 stories loaded');
  });
  it('carries the counts through the feed view', () => {
    const feed = mapFeed([{items: [], total: 9, reportsTotal: 12, hiddenNotNews: 3} as any], {}, NOW);
    expect([feed.total, feed.reportsTotal, feed.hiddenNotNews]).toEqual([9, 12, 3]);
  });
});
