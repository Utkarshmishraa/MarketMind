import {describe, expect, it} from 'vitest';
import {cardDetail, cardRow, groupCards, periodState, reviewKpis} from '../components/backtesting/day-review';

// T-1594: the Day review view model. The service sends the period and the cards; the page's own clock decides open vs
// history, and the cards you have not marked come first. SIMULATED fixtures.
const body = {
  status: 'OK', session: '2026-10-23', as_of: '2026-10-23T16:10:00+05:30',
  period: {opens_at: '2026-10-23T15:40:00+05:30', closes_at: '2026-10-26T09:00:00+05:30'},
  groups: {target: 'Reached target 1', stop: 'Stopped out', not_triggered: 'Entry price never reached'},
  counts: {paper_net_rupees_1_lot: -250, paper_priced: 2},
  cards: [
    {idea_id: 'A', time: '2026-10-23T10:00:00+05:30', outcome: {group: 'target', net_rupees_1_lot: 300}, feedback: {verdict: 'worked', tags: []}},
    {idea_id: 'B', time: '2026-10-23T11:00:00+05:30', outcome: {group: 'stop', net_rupees_1_lot: -550}, feedback: null},
    {idea_id: 'C', time: '2026-10-23T09:30:00+05:30', outcome: {group: 'stop', net_rupees_1_lot: null}, feedback: {verdict: 'did_not_work', tags: ['news']}},
    {idea_id: 'D', time: '2026-10-23T12:00:00+05:30', outcome: {group: 'not_triggered', net_rupees_1_lot: null}, feedback: null},
  ],
};
const at = s => Date.parse(s);

describe('Day review model', () => {
  it('is open from the close until the next session 09:00, then history', () => {
    expect(periodState(body, at('2026-10-23T15:00:00+05:30'))).toBe('not_yet');
    expect(periodState(body, at('2026-10-23T16:10:00+05:30'))).toBe('open');
    expect(periodState(body, at('2026-10-26T08:30:00+05:30'))).toBe('open');
    expect(periodState(body, at('2026-10-26T09:15:00+05:30'))).toBe('history');
    expect(periodState({period_state: 'OPEN'}, NaN)).toBe('open');
  });

  it('puts groups with cards to review first, and inside a group the unmarked cards first', () => {
    const groups = groupCards(body);
    expect(groups.map(g => g.id)).toEqual(['stop', 'not_triggered', 'target']);
    expect(groups[0].cards.map(c => c.idea_id)).toEqual(['B', 'C']);
    expect(groups[0].open).toBe(1);
  });

  it('says an unpriced or never-entered card in words, never as zero', () => {
    expect(cardRow({...body.cards[3], idea_id: 'D'}).result).toBe('no trade to price');
    expect(cardRow(body.cards[2]).result).toBe('no rupee result (not priced)');
    expect(cardRow(body.cards[1]).result).toBe('−Rs 550 per lot after costs');
  });

  it('explains that RECORDED_LIVE means MarketMind recorded the bars during the live session', () => {
    const detail = cardDetail({symbol: 'NIFTY', bar_source: 'RECORDED_LIVE'}, {symbols: {NIFTY: {source: 'RECORDED_LIVE', words: 'recorded live, not exchange history'}}});
    expect(detail.facts).toContainEqual(['Session price data', "MarketMind's own recording from a live session · not Kite exchange history"]);
    expect(JSON.stringify(detail)).not.toContain('RECORDED_LIVE');
  });

  it('counts the marks from the cards and takes the paper net from the service', () => {
    const k = Object.fromEntries(reviewKpis(body, 'open').map(x => [x.id, x]));
    expect(k.review.value).toBe('2');
    expect(k.worked.value).toBe('1');
    expect(k.failed.value).toBe('1');
    expect(k.net.value).toBe('−₹250');
    expect(reviewKpis({status: 'UNAVAILABLE', reason: 'no session'}, 'unknown')[0].reason).toBe('no session');
  });
});
