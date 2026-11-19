// T-3968 (click audit 17 Nov 2026, News › India): the KPI said 'Your trades and holdings 6 stocks' and the card beside
// it 'Your trades and holdings · 15'. Root cause: the card counted every line of yours, the 9 with no story included,
// while its KPI counts your stocks in the news. The card counts what its KPI counts; the quiet stocks stay on its
// 'No news' line. SIMULATED stories; no clock.
import {describe, expect, it} from 'vitest';
import {groupBySymbol, holdingLines} from '../components/ai/news/priority';
import {newsCardPlan, newsKpis} from '../components/ai/news/news-screens';
import type {StoryView} from '../components/ai/news/model';

const story = (symbol: string) => ({key: `k-${symbol}`, id: `k-${symbol}`, title: `${symbol} wins an order`, symbols: [symbol],
  publishedAt: '2026-11-17T05:00:00+00:00', india: false, outletCount: 1}) as unknown as StoryView;
const MINE = {positions: ['SBIN', 'RECLTD'], holdings: ['TATAPOWER', 'WAAREEENER', 'ITC']};
const ok = {status: 'ok' as const, loaded: 5, matching: 5};
const viewOf = (stories: StoryView[]) => ({...groupBySymbol(stories, MINE), mine: holdingLines(stories, MINE, 'ok')});

describe('T-3968 the card and its KPI count the same stocks', () => {
  it('counts your stocks with a story, not every line', () => {
    const stories = [story('SBIN'), story('ITC'), story('WIPRO')];
    const view = viewOf(stories);
    expect(view.mine).toHaveLength(5);                                   // a line for every stock of yours
    const card = newsCardPlan(view, ok)[0];
    const kpi = newsKpis([{items: [], fetchedAt: '2026-11-17T05:10:00+00:00'}], {stories, view, now: Date.parse('2026-11-17T05:12:00+00:00')})[0];
    expect([kpi.value, kpi.unit]).toEqual(['2', 'stocks']);
    expect(card).toMatchObject({id: 'mine', title: 'Your trades and holdings · 2', count: 2});   // old: '· 5', count 5
    expect(card.rows).toHaveLength(5);                                   // the quiet stocks are still on the card
  });

  it('with none of yours in the news the card carries no count, and still lists your stocks', () => {
    const card = newsCardPlan(viewOf([story('WIPRO')]), ok)[0];
    expect(card.title).toBe('Your trades and holdings');                 // old: 'Your trades and holdings · 5'
    expect(card.count).toBeUndefined();
    expect(card.rows).toHaveLength(5);
  });
});
