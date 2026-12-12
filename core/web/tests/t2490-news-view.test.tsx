// @vitest-environment node
// T-2490 (owner 30 Oct 2026: "look at the screen and understand what has to be done"): the News page model. Stories
// grouped BY SYMBOL and ranked positions > holdings > ideas > other stocks > stories naming no stock; the KPI
// strip answers "what touches me, how big is the move, how new" in numbers; one-line empty / loading / error states;
// nothing shown twice. Fixture stories, positions, holdings and ideas (SIMULATED); fixed clock.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {readFileSync} from 'node:fs';
import {join} from 'node:path';
import {renderToStaticMarkup, renderToString} from 'react-dom/server';
import {DrawerProvider} from '../components/ui/Drawer';
import {mapStory, rowTime} from '../components/news/model';
import {symbolKind, groupBySymbol, holdingSymbols, ideaSymbols, movesBySymbol, moveText, positionSymbols, symbolsNeedingPrice,
  underlyingOf, MOVE_UNAVAILABLE} from '../components/news/priority';
import {newsCardPlan, newsKpis, NEWS_STALE_AFTER_S} from '../components/news/news-screens';
import {Move, NewsToolbar, StoryFull, StoryRows, SymbolRows} from '../components/news/NewsBoard';
import {storiesOn} from '../lib/story-match';

const NOW = Date.parse('2026-10-30T06:00:00Z');   // 11:30 IST
const story = (id: string, title: string, tickers: string[], publishedAt: string, extra = {}) =>
  mapStory({id, title, url: `https://x.test/${id}`, publishedAt, tickers, region: 'IN', ...extra} as any, NOW);

const stories = [
  story('a', 'Index rally', ['NIFTY'], '2026-10-30T05:00:00Z'),
  story('b', 'Infosys results', ['INFY'], '2026-10-30T03:00:00Z'),
  story('c', 'Reliance new unit', ['RELIANCE'], '2026-10-30T04:00:00Z'),
  story('d', 'Tata Motors recall', ['TATAMOTORS'], '2026-10-30T02:00:00Z'),
  story('e', 'HDFC Bank note', ['HDFCBANK'], '2026-10-30T01:00:00Z'),
  story('f', 'Reliance and Infosys, older', ['RELIANCE', 'INFY'], '2026-10-29T05:00:00Z'),
  story('g', 'Undated oil story', [], ''),
  story('h', 'Rupee falls', [], '2026-10-30T05:30:00Z', {indiaImpact: [{channel: 'currency', interpretation: 'x'}]}),
  story('i', 'SBI holds rates', ['SBIN'], '2026-10-30T05:50:00Z', {indiaImpact: [{channel: 'rates', interpretation: 'y'}]}),
];
const kite = [{symbol: 'RELIANCE26NOVFUT', underlying: 'RELIANCE', qty: 250}, {symbol: 'NIFTY2511324500CE', underlying: 'NIFTY', qty: 0}];
const holdings = [{symbol: 'INFY', quantity: 10, dayChangePct: -1.2}, {symbol: 'SBIN', quantity: 0}];
const ideas = {ideas: [{payload: {contract: {underlying: 'HDFCBANK'}}}, {payload: {contract: {tradingsymbol: 'TATAMOTORS26NOV900CE'}}}]};
const mine = {positions: positionSymbols(kite), holdings: holdingSymbols(holdings), ideas: ideaSymbols(ideas)};
const moves = movesBySymbol(holdings, {prices: [{symbol: 'RELIANCE', ltp: 1030, close: 1000}, {symbol: 'TATAMOTORS', ltp: 0, close: 0}]});
const view = groupBySymbol(stories, {...mine, moves});
const page = {fetchedAt: '2026-10-30T05:59:00Z', total: 120, ingestion: {sourceCount: 18, errors: [{source: 'Reuters RSS', error: 'timeout'}]}, items: []} as any;
const byId = <T extends {id: string}>(list: T[]) => Object.fromEntries(list.map((k) => [k.id, k])) as Record<string, T>;

describe('T-2490 your own symbols', () => {
  it('reads the underlying of a contract and ignores closed positions and sold shares', () => {
    expect(underlyingOf('RELIANCE26NOVFUT')).toBe('RELIANCE');
    expect(underlyingOf('M&M26NOV3000CE')).toBe('M&M');
    // T-3180: old code dropped every digit: NIFTYNXT50 read NIFTYNXT, and 360ONE read nothing, so their news never matched
    expect(underlyingOf('NIFTYNXT5026NOV70000CE')).toBe('NIFTYNXT50');
    expect(underlyingOf('NIFTYNXT5026NOVFUT')).toBe('NIFTYNXT50');
    expect(underlyingOf('360ONE26NOV1100PE')).toBe('360ONE');
    expect(underlyingOf('360ONE')).toBe('360ONE');
    expect(underlyingOf('3MINDIA')).toBe('3MINDIA');
    expect(underlyingOf('NIFTY2511324500CE')).toBe('NIFTY');
    expect(underlyingOf('NIFTY25N1324500PE')).toBe('NIFTY');
    expect(underlyingOf('WIPRO26NOV202.5CE')).toBe('WIPRO');
    expect(underlyingOf('BAJAJ-AUTO26NOV9000CE')).toBe('BAJAJ-AUTO');
    expect(underlyingOf('NIFTY 50')).toBe('NIFTY');
    expect(underlyingOf(null)).toBe('');
    expect(mine).toEqual({positions: ['RELIANCE'], holdings: ['INFY'], ideas: ['HDFCBANK', 'TATAMOTORS']});
  });
});

describe('T-2490 grouping by symbol and ranking', () => {
  it('one row per symbol, ranked position > holding > idea > other; stories naming no stock apart', () => {
    expect(view.mine.map((r) => [r.symbol, r.tie])).toEqual([['RELIANCE', 'position'], ['INFY', 'holding']]);
    expect(view.watch.map((r) => [r.symbol, r.tie])).toEqual([['TATAMOTORS', 'idea'], ['HDFCBANK', 'idea']]);
    expect(view.other.map((r) => r.symbol)).toEqual(['SBIN']);   // NIFTY is an index: market-wide, not a stock
    // T-2507: one Market-wide list of the stories naming no stock, a channel into Indian markets first (was "India effect")
    expect(view.market.map((s) => s.title)).toEqual(['Rupee falls', 'Index rally', 'Undated oil story']);
    expect(view).not.toHaveProperty('india');
  });
  it('a row holds every story naming its symbol, newest first', () => {
    const rel = view.mine[0];
    expect(rel.stories.map((s) => s.title)).toEqual(['Reliance new unit', 'Reliance and Infosys, older']);
    expect(rel.newestAt).toBe('2026-10-30T04:00:00Z');
    expect(view.mine[1].stories.map((s) => s.title)).toEqual(['Infosys results', 'Reliance and Infosys, older']);
  });
  it('says why in plain words and marks an India-effect symbol', () => {
    expect(view.mine.map((r) => r.why)).toEqual(['You have an open position in RELIANCE', 'You hold INFY']);
    expect(view.watch.map((r) => r.why)).toEqual(['TATAMOTORS is in a live MarketMind idea today', 'HDFCBANK is in a live MarketMind idea today']);
    expect(groupBySymbol(stories, {positions: ['INFY'], holdings: ['INFY']}).mine[0].why).toBe('You hold INFY and have an open position in it');
    expect(view.other[0].india).toBe(true);
  });
  it('moves come from Kite holdings or the batched price read, else "not available"; never invented', () => {
    expect(view.mine.map((r) => r.move.text)).toEqual(['+3.00% today', '−1.20% today']);
    expect(view.watch[0].move).toMatchObject({pct: null, text: MOVE_UNAVAILABLE});
    expect(moveText(undefined)).toBe(MOVE_UNAVAILABLE);
  });
  it('asks prices for your stocks in the news that Kite holdings did not price, capped, then the other stocks shown (T-3881)', () => {
    expect(symbolsNeedingPrice(view, movesBySymbol(holdings, null))).toEqual(['RELIANCE', 'TATAMOTORS', 'HDFCBANK', ...view.other.map((r) => r.symbol)]);
    expect(symbolsNeedingPrice(view, movesBySymbol(holdings, null), 20, 0)).toEqual(['RELIANCE', 'TATAMOTORS', 'HDFCBANK']);
    expect(symbolsNeedingPrice(view, new Map(), 2, 0)).toHaveLength(2);
  });
  it('with nothing of yours, every stock is "other"', () => {
    const v = groupBySymbol(stories, {});
    expect([v.mine.length, v.watch.length]).toEqual([0, 0]);
    expect(v.other.map((r) => r.symbol).sort()).toEqual(['HDFCBANK', 'INFY', 'RELIANCE', 'SBIN', 'TATAMOTORS']);
  });
  it('nothing twice: a story sits in at most one card section unless it names several stocks (then once per stock row)', () => {
    const symbolless = new Set(view.market.map((s) => s.key));
    const inRows = [...view.mine, ...view.watch, ...view.other].flatMap((r) => r.stories.map((s) => s.key));
    expect(inRows.some((k) => symbolless.has(k))).toBe(false);
    for (const r of [...view.mine, ...view.watch, ...view.other]) expect(new Set(r.stories.map((s) => s.key)).size).toBe(r.stories.length);
  });
});

describe('T-2490 refinements: what a symbol is, and card widths', () => {
  it('headlines and source summaries stay complete, wrap, and use readable card text', () => {
    const title = 'A long market headline that should wrap inside a news card without losing its ending';
    const summary = 'The source summary explains the event in full and remains visible below the headline without clipping or truncation.';
    const item = story('long', title, [], '2026-10-30T05:30:00Z', {description: summary});
    const html = renderToStaticMarkup(<DrawerProvider><StoryRows stories={[item]} now={NOW} /></DrawerProvider>);
    expect(html).toContain(title);
    expect(html).toContain(summary);
    expect(html).toContain('data-testid="news-lede"');
    const css = readFileSync(join(__dirname, '..', 'components', 'news', 'News.module.css'), 'utf8');
    const headline = css.match(/\.line2,\s*\.line2Strong\s*\{([^}]+)\}/)?.[1] || '';
    const lede = css.match(/\.lede\s*\{([^}]+)\}/)?.[1] || '';
    expect(headline).toMatch(/overflow-wrap:\s*break-word/);
    expect(lede).toMatch(/overflow-wrap:\s*break-word/);
    expect(lede).toMatch(/font-size:\s*var\(--f14\)/);
    expect(`${headline} ${lede}`).not.toMatch(/text-overflow|line-clamp|max-height|overflow:\s*(?:hidden|auto|scroll)/);
  });

  it('one rule: indices, commodities and currency pairs are not stocks', () => {
    for (const s of ['NIFTY', 'NIFTY50', 'NIFTYBANK', 'BANKNIFTY', 'FINNIFTY', 'SENSEX']) expect(symbolKind(s)).toBe('index');
    for (const s of ['XAUUSD', 'XAGUSD', 'CRUDEOIL']) expect(symbolKind(s)).toBe('commodity');
    expect(['USDINR', 'EURUSD'].map(symbolKind)).toEqual(['currency', 'currency']);
    for (const s of ['INFY', 'RELIANCE', 'NIFTYBEES', 'GOLDBEES', 'M&M']) expect(symbolKind(s)).toBe('stock');   // ETFs trade like stocks
  });
  it('their stories go market-wide, not under "Other stocks"; an index you hold still gets its row; a mixed story keeps its stock', () => {
    const list = [story('x', 'Gold jumps', ['XAUUSD', 'XAGUSD'], '2026-10-30T05:00:00Z'), story('y', 'Sensex ends up', ['SENSEX'], '2026-10-30T04:00:00Z'),
      story('z', 'Infosys and Nifty', ['INFY', 'NIFTY50'], '2026-10-30T03:00:00Z')];
    const v = groupBySymbol(list, {});
    expect(v.other.map((r) => r.symbol)).toEqual(['INFY']);
    expect(v.market.map((s) => s.title)).toEqual(['Gold jumps', 'Sensex ends up']);
    expect(groupBySymbol(list, {positions: ['SENSEX']}).mine.map((r) => r.symbol)).toEqual(['SENSEX']);
  });
});

describe('T-2490 KPI strip', () => {
  it('T-2507 (design 8.2): one tile per card in the cards\' order, then Newest and Feed; no vanity counts, no index prices', () => {
    const k = newsKpis([page], {stories, view, now: NOW});
    expect(k.map((x) => x.label)).toEqual(['Your trades and holdings', 'Today’s ideas', 'Market-wide', 'Newest', 'Feed']);
    const v = byId(k);
    expect(v.yours).toMatchObject({value: '2', unit: 'stocks', change: '3 stories', state: 'act'});   // RELIANCE, INFY: b c f
    expect(v.watch).toMatchObject({value: '2', unit: 'stocks', change: '2 stories', state: 'dec'});    // TATAMOTORS, HDFCBANK: d e
    expect(v.market).toMatchObject({value: '3', unit: 'stories'});
    expect(v.feed).toMatchObject({value: 'Partial', change: '1 failed', reason: 'Failed: Reuters RSS (1 outlet) · open for each source and what it costs', state: 'act', outlets: 18});
    expect(v.feed.failures).toMatchObject([{source: 'Reuters RSS', error: 'timeout', at: '2026-10-30T05:59:00Z', kind: 'outlet'}]);
    expect(v.newest).toMatchObject({value: '10', unit: 'min ago'});
    for (const gone of ['mover', 'fresh', 'india']) expect(v[gone], gone).toBeUndefined();
    for (const x of k) {
      expect(String(x.value ?? '').length, `${x.id} value`).toBeLessThanOrEqual(10);
      expect(String(x.change ?? '').length, `${x.id} change`).toBeLessThanOrEqual(12);
      expect(x).toMatchObject({staleAfterS: NEWS_STALE_AFTER_S});
    }
    expect(k.some((x) => /NIFTY|outlets|library/i.test(String(x.label)))).toBe(false);   // index prices: market strip; library: System › AI
  });
  it('honest unknowns: no story of yours, your reads not answered, still loading', () => {
    const none = byId(newsKpis([page], {stories, view: groupBySymbol(stories, {}), now: NOW}));
    expect(none.yours).toMatchObject({value: '0', state: 'info'});
    expect(none.watch).toMatchObject({value: '0', state: 'info'});
    const unread = byId(newsKpis([page], {stories, view: groupBySymbol(stories, {}), mineState: 'none', now: NOW}));
    expect(unread.yours).toMatchObject({value: null, reason: 'your positions, holdings and ideas could not be read'});
    expect(unread.watch).toMatchObject({value: null, reason: 'your positions, holdings and ideas could not be read'});
    const loading = newsKpis([page], {stories, view, mineState: 'loading', now: NOW});
    expect(loading.slice(0, 2).every((x) => x.loading)).toBe(true);
    expect(loading[4].value).toBe('Partial');
  });
  it('feed: loading, failed, closed market', () => {
    expect(newsKpis([undefined], {stories: [], view}).every((k) => k.loading)).toBe(true);
    expect(newsKpis([undefined], {stories: [], view, failed: true}).every((k) => k.reason === 'the news feed did not answer')).toBe(true);
    const ok = {...page, ingestion: {sourceCount: 4, errors: []}};
    expect(byId(newsKpis([ok], {stories, view, now: NOW})).feed).toMatchObject({value: 'OK', change: '4 outlets', state: 'ok', failures: []});
    expect(newsKpis([ok], {stories, view, now: NOW, closed: true}).every((k) => k.closed === true)).toBe(true);
  });
});

describe('T-2490 cards', () => {
  const ok = {status: 'ok' as const, loaded: 9, matching: 9};
  it('reading order (T-2507): your trades and holdings (act), today’s ideas (watch), market-wide, then other stocks', () => {
    const plan = newsCardPlan(view, ok);
    // T-4056: every section keeps its card; the ones with stories, in order
    const told = plan.filter((p) => p.count);
    // T-4285: no story here can change a position (no company or regulator mark, none high impact), so the card is watch, not act now
    expect(told.map((p) => [p.id, p.urgency, p.count])).toEqual([['mine', 'watch', 2], ['watch', 'watch', 2], ['market', 'info', 3], ['other', 'info', 1]]);
    const marked = (marks: object) => ({...view, mine: view.mine.map((r, i) => (i ? r : {...r, stories: r.stories.map((s) => ({...s, marks}))}))});
    const urgencyOf = (v: typeof view) => newsCardPlan(v, ok).find((p) => p.id === 'mine')?.urgency;
    expect(urgencyOf(marked({category: 'Company'} as never))).toBe('act');        // a company event can change a position
    expect(urgencyOf(marked({category: 'Routine filing'} as never))).toBe('watch');   // an ETF notice cannot (live 20 Nov)
    expect(urgencyOf(marked({category: 'Routine filing', high: true} as never))).toBe('act');
    expect(told.map((p) => p.title)).toEqual(['Your trades and holdings · 2', 'Today’s ideas · 2', 'Other market news · 3', 'Other stocks · 1']);
    expect(plan.some((p) => /India effect/.test(p.title))).toBe(false);
    expect(plan.length).toBeLessThanOrEqual(10);
  });
  it('nothing of yours: "Your trades and holdings" says so in its own place (the same name as its KPI); unread sources are named', () => {
    const plan = newsCardPlan(groupBySymbol(stories, {}), {...ok, unread: ['positions (Kite)']});
    expect(plan[0]).toMatchObject({id: 'mine', title: 'Your trades and holdings', line: 'No story shown names a stock you hold, trade, watch or have an idea on.', footer: 'Not read: positions (Kite)'});
    expect(newsCardPlan(groupBySymbol(stories, {}), {...ok, mineState: 'none', unread: ['a', 'b']})[0]).toMatchObject({
      line: 'Your positions, holdings and ideas could not be read, so no story is matched to them.', footer: undefined});
    expect(newsCardPlan(groupBySymbol(stories, {}), {...ok, mineState: 'loading'})[0].line).toBe('Reading your positions, holdings and ideas…');
    expect(newsCardPlan(view, {...ok, unread: ['ideas']})[0].footer).toBe('Not read: ideas');
  });
  it('loading, error, empty feed and refreshing are each one line; no match keeps every card, each saying so (T-4056)', () => {
    // T-2565: the feed's first read pending is one titled loading card (was no card: a blank grid)
    expect(newsCardPlan(view, {status: 'loading', loaded: 0, matching: 0})).toEqual([{id: 'loading', title: 'Market news', urgency: 'info', line: 'Reading the news feed…'}]);
    expect(newsCardPlan(view, {status: 'error', error: 'HTTP 502', loaded: 0, matching: 0})).toEqual([{id: 'none', title: 'Market news', urgency: 'info', state: 'na', line: 'HTTP 502'}]);
    expect(newsCardPlan(view, {status: 'ok', loaded: 0, matching: 0, noSources: 'No configured news sources responded.'})[0]).toMatchObject({title: 'No stories', line: 'No configured news sources responded.'});
    expect(newsCardPlan(view, {status: 'ok', loaded: 0, matching: 0, refreshing: true})[0].title).toBe('Checking the news feed');
    const none = newsCardPlan(groupBySymbol([], {}), {status: 'ok', loaded: 9, matching: 0});
    expect(none.map((p) => p.id)).toEqual(newsCardPlan(view, ok).map((p) => p.id));
    expect(none.slice(1).every((p) => p.line === 'Nothing here matches these filters.')).toBe(true);
    // an index with no story at all (the server answers none) keeps every card too
    const empty = newsCardPlan(groupBySymbol([], {}), {status: 'ok', loaded: 0, matching: 0, narrowed: true});
    expect(empty.map((p) => p.id)).toEqual(none.map((p) => p.id));
  });
});

describe('T-2490 rows, drawer content and toolbar (server render)', () => {
  afterEach(() => vi.restoreAllMocks());
  it('a symbol row: symbol, coloured signed move, tie chip, count, IST time, newest headline', () => {
    const html = renderToStaticMarkup(<DrawerProvider><SymbolRows rows={view.mine} now={NOW} /></DrawerProvider>);
    expect(html).toContain('data-symbol="RELIANCE"');
    expect(html).toMatch(/data-tone="up"[^>]*>\+3\.00%</);
    expect(html).toMatch(/data-tone="down"[^>]*>−1\.20%</);
    expect(html).toContain('>Position<');
    expect(html).toContain('2 stories');
    expect(html).toContain('09:30 IST');   // 04:00Z
    expect(html).toContain('Reliance new unit');
    const na = renderToStaticMarkup(<Move pct={null} />);
    expect(na).toContain(`title="${MOVE_UNAVAILABLE}"`);
  });
  it('story rows and the story drawer: source and original link, no uncited AI summary (T-3119)', () => {
    const story = mapStory({id: 'z', title: 'Rupee note', url: 'https://x.test/z', publishedAt: '2026-10-30T05:30:00Z', region: 'IN', description: 'From the feed.', tickers: [],
      aiPreview: {status: 'SUMMARISED', summary: 'Short summary', provider: 'ollama', model: 'qwen3:8b'}} as any, NOW);
    expect(renderToStaticMarkup(<DrawerProvider><StoryRows stories={[story]} now={NOW} /></DrawerProvider>)).not.toContain('AI summary');
    const full = renderToStaticMarkup(<StoryFull story={story} />);
    expect(full).not.toContain('Short summary');
    expect(full).not.toContain('AI ·');
    expect(full).toContain('From the source:');
    expect(full).toContain('Read the original');
  });
  it('times are IST: today as a clock, older days as a date, missing said so', () => {
    expect(rowTime('2026-10-30T05:50:00Z', NOW)).toBe('11:20 IST');
    expect(rowTime('2026-10-29T05:00:00Z', NOW)).toBe('29 Oct');
    expect(rowTime('', NOW)).toBe('time n/a');
  });
  it('the toolbar is one slim row of compact .ui-btn buttons; no library or index figures', () => {
    const html = renderToStaticMarkup(<NewsToolbar windowHours={72} onWindow={() => {}} search="" onSearch={() => {}} linkedOnly onLinked={() => {}}
      count="9 shown · 9 of 120 loaded" onRefresh={() => {}} refreshing={false} refreshDisabled={false} onMore={() => {}} moreLabel="Load more" moreDisabled={false} error="" />);
    expect(html.match(/class="ui-btn"/g)).toHaveLength(2);
    expect(html).toContain('aria-label="Publication window"');
    expect(html).toContain('aria-label="Search headlines"');
    expect(html).toContain('NSE-linked only');
    expect(html).toContain('9 shown · 9 of 120 loaded');
    expect(html).not.toMatch(/System › AI|library/i);
  });
  it('server rendering emits no layout-effect warnings', () => {
    const error = vi.spyOn(console, 'error').mockImplementation(() => {});
    renderToString(<DrawerProvider><SymbolRows rows={view.other} now={NOW} /><StoryRows stories={view.market} now={NOW} /></DrawerProvider>);
    expect(error.mock.calls.flat().join(' ')).not.toContain('useLayoutEffect does nothing on the server');
  });
});

// T-2507 (design 8.2: "research News -> link"): other pages link to /news?symbol=X; the page then shows that symbol's
// stories from the one matcher (lib/story-match storiesOn), an index by the news tag. Fails on the old
// code: the page read no ?symbol= and story-match had no storiesOn.
describe('T-2507 /news?symbol= shows one symbol\'s stories', () => {
  it('a stock or an index by its tag only; nothing for no symbol', () => {
    expect(storiesOn(stories, 'reliance').map((s) => s.title)).toEqual(['Reliance new unit', 'Reliance and Infosys, older']);
    const nifty = [...stories, story('n', 'NIFTY 50 slips at the close', [], '2026-10-30T05:40:00Z'), story('m', 'NIFTYBEES inflows', [], '2026-10-30T05:41:00Z')];
    expect(storiesOn(nifty, 'NIFTY').map((s) => s.title)).toEqual(['Index rally']);
    expect(storiesOn(stories, '')).toEqual([]);
    expect(storiesOn(stories, '<x>')).toEqual([]);
  });
  it('the route passes ?symbol= to the board, which names the filter with a way back to all stories', () => {
    const route = readFileSync(join(__dirname, '..', 'app', 'news', 'page.jsx'), 'utf8');
    expect(route).toMatch(/symbol=\{typeof params\.symbol === 'string' \? params\.symbol : ''\}/);
    const html = renderToStaticMarkup(<NewsToolbar windowHours={72} onWindow={() => {}} search="" onSearch={() => {}} linkedOnly={false} onLinked={() => {}}
      count="2 shown" onRefresh={() => {}} refreshing={false} refreshDisabled={false} onMore={() => {}} moreLabel="Load more" moreDisabled={false} error=""
      focus="NIFTY" allHref="/news" />);
    expect(html).toContain('data-testid="news-focus"');
    expect(html).toMatch(/Only NIFTY 50 · <a href="\/news">Show all<\/a>/);
  });
});
