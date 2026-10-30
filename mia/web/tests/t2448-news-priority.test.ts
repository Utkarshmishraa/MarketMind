// T-2448: News ranked by what touches the trader. Fixture stories, positions, holdings, watchlist and ideas; fixed clock.
import {describe, expect, it} from 'vitest';
import {mapStory} from '../components/ai/news/model';
import {holdingSymbols, ideaSymbols, movesBySymbol, moveText, positionSymbols, rankStories, symbolsNeedingPrice,
  underlyingOf, watchlistSymbols, MOVE_UNAVAILABLE} from '../components/ai/news/priority';

const NOW = Date.parse('2026-10-30T06:00:00Z');
const story = (id: string, title: string, tickers: string[], publishedAt: string, extra = {}) =>
  mapStory({id, title, url: `https://x.test/${id}`, publishedAt, tickers, region: 'IN', ...extra} as any, NOW);

const stories = [
  story('a', 'Market wide rally', ['NIFTY'], '2026-10-30T05:00:00Z'),
  story('b', 'Infosys results', ['INFY'], '2026-10-30T03:00:00Z'),
  story('c', 'Reliance new unit', ['RELIANCE'], '2026-10-30T04:00:00Z'),
  story('d', 'Tata Motors recall', ['TATAMOTORS'], '2026-10-30T02:00:00Z'),
  story('e', 'HDFC Bank note', ['HDFCBANK'], '2026-10-30T01:00:00Z'),
  story('f', 'Reliance again, older', ['RELIANCE'], '2026-10-29T05:00:00Z'),
  story('g', 'Undated oil story', [], ''),
  story('h', 'Rupee falls', [], '2026-10-30T05:30:00Z', {indiaImpact: [{channel: 'currency', interpretation: 'x'}]}),
];
const kite = {net: [{tradingsymbol: 'RELIANCE26NOVFUT', quantity: 250}, {tradingsymbol: 'NIFTY2511324500CE', quantity: 0}]};
const holdings = [{symbol: 'INFY', quantity: 10, dayChangePct: -1.2}, {symbol: 'SBIN', quantity: 0}];
const watchlist = {cards: [{tradingsymbol: 'TATAMOTORS26NOV900CE'}]};
const ideas = {ideas: [{payload: {contract: {underlying: 'HDFCBANK'}}}]};

describe('T-2448 own symbols', () => {
  it('reads the underlying of a contract and ignores closed positions and sold shares', () => {
    expect(underlyingOf('RELIANCE26NOVFUT')).toBe('RELIANCE');
    expect(underlyingOf('M&M26NOV3000CE')).toBe('M&M');
    expect(positionSymbols(kite)).toEqual(['RELIANCE']);
    expect(holdingSymbols(holdings)).toEqual(['INFY']);
    expect(watchlistSymbols(watchlist)).toEqual(['TATAMOTORS']);
    expect(ideaSymbols(ideas)).toEqual(['HDFCBANK']);
  });
});

describe('T-2448 ranking', () => {
  const mine = {positions: positionSymbols(kite), holdings: holdingSymbols(holdings), watchlist: watchlistSymbols(watchlist), ideas: ideaSymbols(ideas)};
  const groups = rankStories(stories, mine);
  it('groups yours first, then watchlist and ideas, then the market; newest first inside a group', () => {
    expect(groups.map((g) => g.id)).toEqual(['mine', 'watch', 'market']);
    expect(groups[0].stories.map((r) => r.story.title)).toEqual(['Reliance new unit', 'Infosys results', 'Reliance again, older']);
    expect(groups[1].stories.map((r) => r.story.title)).toEqual(['Tata Motors recall', 'HDFC Bank note']);
    expect(groups[2].stories.map((r) => r.story.title)).toEqual(['Rupee falls', 'Market wide rally', 'Undated oil story']);   // undated last
  });
  it('says why in plain words', () => {
    expect(groups[0].stories[0].why).toBe('You have an open position in RELIANCE');
    expect(groups[0].stories[1].why).toBe('You hold INFY');
    expect(groups[1].stories[0].why).toBe('TATAMOTORS is on your outside-call watchlist');
    expect(groups[1].stories[1].why).toBe('HDFCBANK is in a live MarketMind idea today');
  });
  it('shows the stock move from holdings or the batched price read, else "not available"; never invents', () => {
    const moves = movesBySymbol(holdings, {prices: [{symbol: 'RELIANCE', ltp: 1010, close: 1000}, {symbol: 'TATAMOTORS', ltp: 0, close: 0}]});
    const g = rankStories(stories, {...mine, moves});
    expect(g[0].stories[0].move?.text).toBe('+1.00% today');
    expect(g[0].stories[1].move?.text).toBe('−1.20% today');
    expect(g[1].stories[0].move?.text).toBe(MOVE_UNAVAILABLE);
    expect(g[2].stories[2].move).toBeNull();   // no stock named: no move
    expect(moveText(null)).toBe(MOVE_UNAVAILABLE);
  });
  it('asks prices only for named stocks Kite holdings did not price, capped', () => {
    expect(symbolsNeedingPrice(groups, movesBySymbol(holdings, null))).toEqual(['RELIANCE', 'TATAMOTORS', 'HDFCBANK']);
    expect(symbolsNeedingPrice(groups, new Map(), 2)).toHaveLength(2);
  });
  it('with nothing of yours, every story is market news', () => {
    expect(rankStories(stories, {}).map((g) => g.id)).toEqual(['market']);
  });
});
