// @vitest-environment node
// UI WP-2 (owner review spec 17 Nov 2026, News N1 N2 N3 N4 N5 N6 N7): the market-wide stories in one card per kind so
// the columns fill; News › World is the world feed by where it matters with its own figures, never India's cards; the
// toolbar is one row with a Filters (n) menu; stocks with no story are one line; a row has at most two chips; a story's
// own text names its outlet; a story with no stock says why in words (T-3738: the AI service's one resolver).
// Fails on the old code: one Market-wide card, World drew "Your trades and holdings" and India's KPIs, three toolbar
// rows, a "No story" row per stock and up to five chips. Fixture stories (SIMULATED); fixed clock.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {DrawerProvider} from '../components/ui/Drawer';
import {mapStory} from '../components/ai/news/model';
import {groupBySymbol} from '../components/ai/news/priority';
import {marketCards, newsCardPlan, newsKpis, worldCardPlan, worldKpis} from '../components/ai/news/news-screens';
import {NewsToolbar, NoNewsLine, StoryFull, StoryRows, symbolChips, toCard} from '../components/ai/news/NewsBoard';

const NOW = Date.parse('2026-11-16T06:00:00Z');
const story = (id: string, title: string, extra: Record<string, unknown> = {}) =>
  mapStory({id, title, url: `https://x.test/${id}`, publishedAt: '2026-11-16T05:00:00Z', tickers: [], region: 'IN', ...extra} as any, NOW);
const marks = (category: string, extra = {}) => ({marks: {category, severity: 'LOW', classified: 'CLASSIFIED', ...extra}});
const ok = {status: 'ok' as const, loaded: 9, matching: 9};
const noop = () => {};
const toolbar = (extra = {}) => renderToStaticMarkup(<NewsToolbar windowHours={72} onWindow={noop} search="" onSearch={noop} linkedOnly={false} onLinked={noop}
  count="120 shown · 120 of 1621 stories loaded from 1726 reports" onRefresh={noop} refreshing={false} refreshDisabled={false} onMore={noop} moreLabel="Load more"
  moreDisabled={false} error="" {...extra} />);

describe('T-4312: a snippet that only repeats the headline is no summary', () => {
  it('the headline again, with a label or outlet beside it, reads as headline only; a real summary stays', () => {
    const same = story('a', 'Change in Director(s)', {description: 'Filing: Change in Director(s)'});
    expect(same.summary).toBe('');
    expect(same.headlineOnly).toBe(true);
    const wire = story('b', 'Japanese investors sought $9.4 billion of shares in Anthropic IPO, sources say', {description: 'Japanese investors sought $9.4 billion of shares in Anthropic IPO, sources say - Mint'});
    expect(wire.headlineOnly).toBe(true);
    const real = story('c', 'Reliance rises', {description: 'Reliance rises after the retail arm reported a 12% profit gain on the quarter, brokers lifted targets.'});
    expect(real.summary).toMatch(/^Reliance rises after the retail arm/);
    expect(real.headlineOnly).toBe(false);
  });
});

describe('News › India: market-wide stories by kind (N1)', () => {
  it('one card per kind in a fixed order; a story from abroad is Global; unmarked stories stay Market-wide', () => {
    const list = [story('a', 'Rates held', marks('MACRO')), story('b', 'SEBI circular', marks('REGULATORY')), story('c', 'Fed cuts', {region: 'US'}),
      story('d', 'Board meeting', marks('ROUTINE')), story('e', 'Old headline'), story('f', 'CPI print', marks('MACRO'))];
    const cards = marketCards(list);
    // T-4056: every kind keeps its card; a kind with no story says so in its place
    expect(cards.map((c) => c.title)).toEqual(['Economy · 2', 'Regulator · 1', 'Global · 1', 'Companies', 'Filings · 1', 'Other market news · 1']);
    expect(cards.find((c) => c.id === 'market-companies')?.line).toBe('No story of this kind in this window.');
    expect(cards.every((c) => c.urgency === 'info')).toBe(true);
    expect(marketCards([story('e', 'Old headline')]).filter((c) => c.count).map((c) => c.title)).toEqual(['Other market news · 1']);
    const plan = newsCardPlan(groupBySymbol(list, {}), ok);
    expect(plan.map((p) => p.id)).toEqual(['mine', 'watch', 'market-economy', 'market-regulator', 'market-global', 'market-companies', 'market-filings', 'market', 'other']);
  });

  it('T-4288: an empty kind card says where its stories are, and a window of days never says when the market opens', () => {
    // two Economy stories and one Regulator story, each naming a stock: they are listed under the stock, so the kind cards
    // are empty here but the Insights tab counts them
    const list = [story('a', 'ITC results', {tickers: ['ITC'], ...marks('MACRO')}), story('b', 'ITC rates', {tickers: ['ITC'], ...marks('MACRO')}),
      story('c', 'SEBI on ITC', {tickers: ['ITC'], ...marks('REGULATORY')})];
    const plan = newsCardPlan(groupBySymbol(list, {}), ok);
    expect(plan.find((p) => p.id === 'market-economy')?.line).toBe('2 stories of this kind in this window name a stock and are listed under it.');
    expect(plan.find((p) => p.id === 'market-regulator')?.line).toBe('1 story of this kind in this window names a stock and is listed under it.');
    expect(plan.find((p) => p.id === 'market-companies')?.line).toBe('No story of this kind in this window.');
    // the empty line is not about today's session (it used to add "Market opens at 09:15")
    const body = toCard(plan.find((p) => p.id === 'market-companies')!, NOW).body as any;
    expect(body.props.children.props.today).toBe(false);
    // the cards that are about today (yours, ideas) keep the session words (T-2549)
    const mine = toCard(plan.find((p) => p.id === 'mine')!, NOW).body as any;
    expect(mine.props.children.props.today).toBe(true);
  });
});

describe('News › World (N2)', () => {
  const world = [story('w1', 'Fed holds', {region: 'US'}), story('w2', 'Oil jumps', {region: 'GLOBAL', indiaImpact: [{channel: 'commodity', interpretation: 'x'}]}),
    story('w3', 'ECB speaks', {region: 'GLOBAL'})];
  it('draws the India effect first, then the US and the rest of the world; never your trades or today\'s ideas', () => {
    const plan = worldCardPlan(world, ok);
    expect(plan.map((p) => p.title)).toEqual(['India effect · 1', 'United States · 1', 'Rest of the world · 1', 'India']);
    expect(plan.map((p) => p.urgency)).toEqual(['watch', 'info', 'info', 'info']);
    expect(plan.some((p) => /Your trades|Today/.test(p.title))).toBe(false);
    expect(worldCardPlan(world, {status: 'loading', loaded: 0, matching: 0})[0].id).toBe('loading');
  });
  it('has its own figures: world stories and India effect, then the feed\'s newest and status', () => {
    const page = {fetchedAt: '2026-11-16T05:59:00Z', total: 3, ingestion: {sourceCount: 5}, items: []} as any;
    const input = {stories: world, view: groupBySymbol(world, {}), now: NOW};
    const k = worldKpis(newsKpis([page], input), [page], input);
    expect(k.map((x) => x.label)).toEqual(['World stories', 'India effect', 'Newest', 'Feed']);
    expect(k.slice(0, 2).map((x) => x.value)).toEqual(['3', '1']);
  });
  it('has no index chips and no NSE-linked box; India keeps them in the Filters menu', () => {
    const w = toolbar({world: true});
    expect(w).not.toContain('data-testid="news-index-filter"');
    expect(w).not.toContain('NSE-linked only');
    expect(toolbar()).toMatch(/data-testid="news-filter-menu"[\s\S]*data-testid="news-index-filter"[\s\S]*NSE-linked only[\s\S]*<\/details>/);
  });
});

describe('the toolbar is one row (N5)', () => {
  it('a Filters button counts what is set; the count is short with the full status as its tooltip', () => {
    expect(toolbar()).toContain('>Filters</summary>');
    expect(toolbar({filterCount: 2, linkedOnly: true})).toContain('>Filters (3)</summary>');
    expect(toolbar()).toMatch(/data-testid="news-count" title="120 shown · 120 of 1621 stories loaded from 1726 reports">120 shown</);
  });
});

describe('rows (N3, N4, N6, N7)', () => {
  const row = (symbol: string, stories: ReturnType<typeof story>[], tie = 'holding', note = 'No story in the last 3 days') =>
    ({symbol, stories, tie, why: 'You hold it', india: true, note, move: {pct: null}, newestAt: stories[0]?.publishedAt || null}) as any;
  it('stocks with no story are one muted line', () => {
    const html = renderToStaticMarkup(<NoNewsLine rows={[row('IRFC', []), row('IREDA', []), row('INFY', [story('x', 'Infosys wins deal')])]} />);
    expect(html).toContain('No news: IRFC, IREDA');
    expect(html).not.toContain('INFY');
  });
  // T-3738: the web's own headline check ("In a list" under a stock its headline does not name) is gone: the server's
  // tags are the AI service's one resolver, so a list story carries no stock of the list, and says so in words.
  it('a list story with no stock says so in words from the resolver, never a guessed chip', () => {
    const list = story('p', 'Brokerages pick 4 stocks to buy including PNB',
      {tickers: [], mentions: ['PNB', 'FEDERALBNK', 'KOTAKBANK', 'SBIN'], entity: {status: 'MULTIPLE', symbol: null, companies: 4, list_article: true}});
    expect(list.symbols).toEqual([]);
    expect(list.subjectNote).toBe('In a list of 4 companies: not about one company');
    const full = renderToStaticMarkup(<DrawerProvider><StoryFull story={list} /></DrawerProvider>);
    expect(full).toContain('data-testid="news-subject-note">In a list of 4 companies: not about one company<');
    expect(full).not.toContain('news-symbol-chip');
    expect(renderToStaticMarkup(<DrawerProvider><StoryRows stories={[list]} now={NOW} /></DrawerProvider>)).toContain('news-subject-note');
    const one = story('q', 'PNB among 4 stocks to buy', {tickers: ['PNB'], entity: {status: 'RESOLVED', symbol: 'PNB', companies: 1, list_article: true}});
    expect(one.subjectNote).toBe('');
    expect(symbolChips(row('PNB', [one])).map((c) => c.text)).not.toContain('In a list');
    expect(story('r', 'Tata shares in focus', {entity: {status: 'AMBIGUOUS', symbol: null}}).subjectNote).toMatch(/^Company not identified/);
    expect(story('s', 'Rates held', {entity: {status: 'UNRESOLVED', symbol: null}}).subjectNote).toBe('');
  });
  it('a row shows at most two chips, the rest in a tooltip; a story\'s own text names its outlet', () => {
    const hot = story('h', 'Big news', {...marks('COMPANY', {severity: 'HIGH', official: true}), publisher: 'Mint', description: 'The outlet text.', indiaImpact: [{channel: 'rates', interpretation: 'x'}]});
    const html = renderToStaticMarkup(<DrawerProvider><StoryRows stories={[hot]} now={NOW} /></DrawerProvider>);
    expect(html.match(/class="ui-chip"/g)?.length).toBeLessThanOrEqual(2);
    expect(html).toContain('data-testid="news-more-chips"');
    expect(html).toMatch(/data-testid="news-lede"><span[^>]*>From [^<]+:<\/span> The outlet text\./);
    expect(symbolChips(row('INFY', [hot])).length).toBeGreaterThan(2);
  });
});
