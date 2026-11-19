// @vitest-environment node
// T-3952 (reopened, live 19 Nov 2026: choosing '7 days' re-issued the names read with window_hours=168, yet the tiles
// said 'Your trades and holdings 6 stocks 189 stories' and 'Today's ideas 3 stocks 7 stories' at 3 days and at 7; the
// 168 h read holds 524 stories for these names against 296). Root cause: the names read took its newest 200 stories
// only, the same 200 in both windows, and today's ideas were counted from the feed's loaded pages, which a window does
// not change. Now the read covers your ideas' stocks too and takes every page of the window (a bounded number), both
// cards and both tiles are counted from it, and a window too large for it says so. Fails on the old code: one page,
// no ideas in the read, ideas counted from the feed. SIMULATED stories.
import {describe, expect, it} from 'vitest';
import {ABOUT_MAX, groupBySymbol, holdingsAbout, HOLDINGS_NEWS_LIMIT, NAMES_NEWS_PAGES, namesOffsets, namesReadState, namesView} from '../components/ai/news/priority';
import {newsKpis} from '../components/ai/news/news-screens';
import type {StoryView} from '../components/ai/news/model';

const story = (key: string, symbols: string[], at = '2026-11-18T10:00:00+05:30') =>
  ({key, id: key, title: `Story ${key}`, symbols, publishedAt: at, india: false, outletCount: 1}) as unknown as StoryView;
const MINE = {positions: ['RELIANCE'], holdings: ['SBIN'], ideas: ['ITC', 'BEL']};
const page = (hasMore: boolean) => ({page: {hasMore}});

describe('the names read covers the whole chosen window', () => {
  it('asks for your ideas with your positions and holdings, in one stable value', () => {
    expect(holdingsAbout(MINE)).toBe('BEL,ITC,RELIANCE,SBIN');
    expect(holdingsAbout({positions: ['RELIANCE'], holdings: ['SBIN']})).toBe('RELIANCE,SBIN');
    expect(holdingsAbout({ideas: ['ITC']})).toBe('ITC');   // old: '' (no read at all for an account with ideas only)
  });

  it('never asks for more names than the broker takes: yours always, the ideas while they fit', () => {
    const ideas = Array.from({length: 400}, (_, i) => `IDEASTOCK${String(i).padStart(3, '0')}`);
    const asked = holdingsAbout({positions: ['RELIANCE', 'NIFTY'], holdings: ['SBIN', 'ZYDUSLIFE'], ideas}).split(',');
    expect(asked.join(',').length).toBeLessThanOrEqual(ABOUT_MAX);
    expect(ABOUT_MAX).toBeLessThan(2000);                                     // the broker's limit on `about`
    expect(asked).toEqual(expect.arrayContaining(['RELIANCE', 'SBIN', 'ZYDUSLIFE', 'NIFTY', 'NIFTY 50']));
    const taken = asked.filter((s) => s.startsWith('IDEASTOCK'));
    expect(taken.length).toBeGreaterThan(100);
    expect(taken).toEqual(ideas.slice(0, taken.length));                       // in name order, none skipped
  });

  it('takes every page of the window once the first page says how many stories it holds', () => {
    expect(namesOffsets(undefined)).toEqual([0]);
    expect(namesOffsets(189)).toEqual([0]);
    expect(namesOffsets(296)).toEqual([0, 200]);            // 3 days, live
    expect(namesOffsets(524)).toEqual([0, 200, 400]);       // 7 days, live: old read stopped at the first 200
    expect(namesOffsets(50_000)).toHaveLength(NAMES_NEWS_PAGES);
    expect(namesOffsets(50_000).at(-1)).toBe((NAMES_NEWS_PAGES - 1) * HOLDINGS_NEWS_LIMIT);
  });

  it('is loading until every page answered, cut when a page failed or the window holds more, ok otherwise', () => {
    expect(namesReadState(undefined, false)).toBe('loading');
    expect(namesReadState(undefined, true)).toBe('failed');
    expect(namesReadState(page(false), false)).toBe('ok');
    expect(namesReadState(page(true), false, [{data: undefined}, {data: page(false)}])).toBe('loading');
    expect(namesReadState(page(true), false, [{data: page(true)}, {data: page(false)}])).toBe('ok');
    expect(namesReadState(page(true), false, [{data: page(true)}, {data: page(true)}])).toBe('cut');   // more than the pages hold
    expect(namesReadState(page(true), false, [{data: page(true)}, {isError: true}])).toBe('cut');
  });

  it('both cards and both tiles count the names read, so a longer window changes them', () => {
    const feed = [story('f1', ['TCS']), story('f2', [])];                      // the feed's loaded pages name none of yours
    const grouped = groupBySymbol(feed, MINE);
    expect(grouped.watch).toEqual([]);                                          // old: Today's ideas counted from this
    const days3 = [story('a', ['SBIN']), story('b', ['ITC'])];
    const days7 = [...days3, story('c', ['SBIN'], '2026-11-13T10:00:00+05:30'), story('d', ['BEL'], '2026-11-12T10:00:00+05:30'),
      story('e', ['ITC'], '2026-11-12T09:00:00+05:30')];
    const tiles = (names: StoryView[]) => {
      const view = namesView(grouped, [...names, ...feed], MINE, 'ok');
      const kpis = newsKpis([{fetchedAt: '2026-11-19T03:30:00Z', items: [], ingestion: {sourceCount: 26}} as any],
        {stories: feed, view, now: Date.parse('2026-11-19T03:31:00Z')});
      return Object.fromEntries(kpis.slice(0, 2).map((k) => [k.id, `${k.value} ${k.unit} ${k.change}`]));
    };
    expect(tiles(days3)).toEqual({yours: '1 stock 1 story', watch: '1 stock 1 story'});
    expect(tiles(days7)).toEqual({yours: '1 stock 2 stories', watch: '2 stocks 3 stories'});
    const view = namesView(grouped, [...days7, ...feed], MINE, 'ok');
    expect(view.mine.map((r) => [r.symbol, r.stories.length])).toEqual([['SBIN', 2], ['RELIANCE', 0]]);
    expect(view.other.map((r) => r.symbol)).toEqual(['TCS']);                   // the rest of the view is the feed's
  });

  it('a window with more stories than the read takes says so on both tiles', () => {
    const view = namesView(groupBySymbol([], MINE), [story('a', ['SBIN']), story('b', ['ITC'])], MINE, 'cut');
    const kpis = newsKpis([{fetchedAt: '2026-11-19T03:30:00Z', items: [], ingestion: {sourceCount: 26}} as any],
      {stories: [], view, now: Date.parse('2026-11-19T03:31:00Z'), namesCut: {read: 1200, total: 2214}});
    for (const id of ['yours', 'watch']) {
      expect(kpis.find((k) => k.id === id)?.reason).toBe('Counted from the newest 1200 of 2214 stories on your names in this window');
    }
    expect(view.mine.find((r) => r.symbol === 'RELIANCE')?.note).toBe('No story among the newest read; more stories exist');
  });
});
