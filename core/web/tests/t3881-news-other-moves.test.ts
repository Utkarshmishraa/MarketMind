// T-3881 (live check 17 Nov 2026, 11:16 IST): News › Other stocks showed 'move n/a' for BANKBARODA, INDUSINDBK, ABB,
// YESBANK and CUMMINSIND with the market open, while Home showed their moves. Root cause: the page asked prices only for
// your own stocks and today's ideas (priority.symbolsNeedingPrice), so an other stock never had a price to compare.
// Now the other stocks the card shows before "more" join the same one batched read, and a row shows its day change;
// a move is missing only when the quote is, with the reason. SIMULATED stories and a fixed quote map; no clock.
import {describe, expect, it} from 'vitest';
import {groupBySymbol, moveFacts, OTHER_NOT_PRICED, OTHER_PRICED, symbolsNeedingPrice} from '../components/ai/news/priority';
import {ROWS_IN_CARD} from '../components/ai/news/news-screens';
import type {StoryView} from '../components/ai/news/model';

const story = (symbol: string, i: number) => ({key: `k-${symbol}`, id: `k-${symbol}`, title: `${symbol} in the news`, symbols: [symbol],
  publishedAt: `2026-11-17T05:${String(59 - i).padStart(2, '0')}:00+00:00`, india: false, outletCount: 1}) as unknown as StoryView;
const OTHERS = ['BANKBARODA', 'INDUSINDBK', 'ABB', 'YESBANK', 'CUMMINSIND'];
const MINE = {positions: ['SBIN'], ideas: ['WIPRO']};
const STORIES = [...['SBIN', 'WIPRO', ...OTHERS].map(story), {...story('NIFTY50', 9), symbols: ['NIFTY50']} as StoryView];
const QUOTES = {prices: [{symbol: 'SBIN', ltp: 1010, close: 1000}, {symbol: 'WIPRO', ltp: 495, close: 500},
  {symbol: 'BANKBARODA', ltp: 303, close: 300}, {symbol: 'INDUSINDBK', ltp: 980, close: 1000}, {symbol: 'ABB', ltp: 7070, close: 7000},
  {symbol: 'CUMMINSIND', ltp: 3846, close: 4000}, {symbol: 'YESBANK', ltp: 0, close: 0}]};

describe('T-3881 other stocks show today’s move', () => {
  it('asks the one batched price read for the other stocks the card shows, after your own', () => {
    const need = symbolsNeedingPrice(groupBySymbol(STORIES, MINE), new Map());
    expect(need).toEqual(['SBIN', 'WIPRO', ...OTHERS]);   // old code: ['SBIN', 'WIPRO']
    expect(need).not.toContain('NIFTY50');                // an index tag is never a stock price read
  });

  it('an other stock row shows its day change from the quote map; missing only when the quote is, with the reason', () => {
    const view0 = groupBySymbol(STORIES, MINE);
    const need = symbolsNeedingPrice(view0, new Map());
    const view = groupBySymbol(STORIES, {...MINE, ...moveFacts({prices: QUOTES, asked: need})});
    const by = Object.fromEntries(view.other.map((r) => [r.symbol, r.move]));
    expect(by.CUMMINSIND).toMatchObject({text: '−3.85% today', reason: ''});   // Home showed -3.85%; old: move n/a
    expect(by.BANKBARODA.text).toBe('+1.00% today');
    expect(by.INDUSINDBK.text).toBe('−2.00% today');
    expect(by.ABB.text).toBe('+1.00% today');
    expect(by.YESBANK).toMatchObject({pct: null, reason: 'No price of YESBANK came back from Kite.'});
  });

  it('prices the rows shown before "more"; a stock further down says why it has no move', () => {
    expect(OTHER_PRICED).toBe(ROWS_IN_CARD);
    const many = Array.from({length: OTHER_PRICED + 3}, (_, i) => story(`OTHER${String.fromCharCode(65 + i)}`, i));
    const view0 = groupBySymbol(many, {});
    const need = symbolsNeedingPrice(view0, new Map());
    expect(need).toEqual(view0.other.slice(0, OTHER_PRICED).map((r) => r.symbol));
    const view = groupBySymbol(many, moveFacts({prices: {prices: []}, asked: need}));
    expect(view.other[OTHER_PRICED].move.reason).toBe(OTHER_NOT_PRICED);
    expect(view.other[0].move.reason).toBe(`The price read did not answer for ${view.other[0].symbol}.`);
  });

  it('T-4287: every one of today’s ideas is asked, also past twenty of your own stocks', () => {
    const names = Array.from({length: 30}, (_, i) => `IDEA${String.fromCharCode(65 + (i % 26))}${i}`);
    const view = groupBySymbol(names.map(story), {ideas: names});
    expect([...symbolsNeedingPrice(view, new Map())].sort()).toEqual([...names].sort());   // old code: the first 20 only
  });

  it('a close made from the recorded minute bars is said so on the row (the broker labels it closeFrom), a day bar is not', () => {
    const prices = {prices: [
      {symbol: 'ABB', ltp: 7070, close: 7000, priceBasis: 'DAY_CLOSE', priceAsOf: '2026-11-19T15:30:00+05:30', closeFrom: 'MINUTE_BARS'},
      {symbol: 'ITC', ltp: 303, close: 300, priceBasis: 'DAY_CLOSE', priceAsOf: '2026-11-19T15:30:00+05:30', closeFrom: null}]};
    const facts = moveFacts({prices, asked: ['ABB', 'ITC'], offMarket: true});
    const view = groupBySymbol([story('ABB', 0), story('ITC', 1)], {...MINE, ...facts});
    const by = Object.fromEntries(view.other.map((r) => [r.symbol, r.move]));
    expect(by.ABB).toMatchObject({fromMinutes: true, session: 'Thu 19 Nov'});
    expect(by.ITC.fromMinutes).toBeUndefined();
  });
});
