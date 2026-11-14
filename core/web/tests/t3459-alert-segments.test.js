// T-3459 (owner 13 Nov 2026: "i am getting alerts but they are mostly for stocks and there is no separation now for
// stock and options"): every alert row knows whether it is an options/F&O alert or a stock alert, and the Alert box
// shows All / Options / Stocks with counts. Fails on the old code: alert-box.js had no alertSegment / inSegment.
import {describe, expect, it} from 'vitest';
import {alertBox, alertSegment, inSegment, SEGMENTS, segmentCounts} from '../components/alerts-global/alert-box';

describe('T-3459 alert segments', () => {
  it('an option or future contract and an index are Options; a stock symbol is Stocks; no symbol is other', () => {
    expect(alertSegment({tradingsymbol: 'NIFTY26N1725300CE', symbol: 'NIFTY'})).toBe('options');
    expect(alertSegment({tradingsymbol: 'RELIANCE26NOV2500PE', symbol: 'RELIANCE'})).toBe('options');
    expect(alertSegment({tradingsymbol: 'BANKNIFTY26JANFUT'})).toBe('options');
    expect(alertSegment({symbol: 'SENSEX'})).toBe('options');
    expect(alertSegment({symbol: 'FORCEMOT'})).toBe('stocks');
    expect(alertSegment({symbol: 'PETRONET', category: 'STOCK_IDEA'})).toBe('stocks');
    expect(alertSegment({})).toBe('other');
  });

  it('a segment keeps its rows, data/service rows and every critical row; All keeps everything', () => {
    const rows = [
      {id: 'a', segment: 'stocks', tier: 'act'}, {id: 'b', segment: 'options', tier: 'act'},
      {id: 'c', segment: 'stocks', tier: 'crit'}, {id: 'd', segment: 'other', tier: 'act'}];
    expect(inSegment(rows, 'options').map((r) => r.id)).toEqual(['b', 'c', 'd']);
    expect(inSegment(rows, 'stocks').map((r) => r.id)).toEqual(['a', 'c', 'd']);
    expect(inSegment(rows, 'all')).toHaveLength(4);
    expect(segmentCounts(rows)).toEqual({all: 4, options: 1, stocks: 2});
    expect(SEGMENTS.map(([k]) => k)).toEqual(['all', 'options', 'stocks']);
  });
});

describe('T-3459 part 2: a taken idea says so instead of vanishing (owner 13 Nov, PNB)', () => {
  const NOW = Date.parse('2026-11-13T04:10:00Z');   // 09:40 IST
  const idea = {event_id: 'e1', alert_key: 'a1', event_type: 'IDEA', category: 'OPTION_IDEA', tier: 'action', event_at: '2026-11-13T04:05:00Z',
    fired_at: '2026-11-13T04:05:00Z', idea_id: 'i1', tradingsymbol: 'PNB26NOV144CE', name: 'PNB NOV 144 CE (SIMULATED)', symbol: 'PNB', rank: 1,
    direction: 'bullish', verification: {ready: false, text: 'Not verified'}};
  const held = {position_id: 'P1', tradingsymbol: 'PNB26NOV144CE', name: 'PNB NOV 144 CE (SIMULATED)', status: 'OPEN',
    opened_at: '2026-11-13T04:07:00Z', link: {idea_id: 'i1', entered_at: '2026-11-13T04:07:00Z'}};
  const monitor = (alerts, active) => ({alerts, active, alerts_derived: [], queue: {items: []},
    alerts_policy: {enabled: true, idea_flow: {window_seconds: 300, rings_per_window: 3}}});
  it('an idea with your open position linked reads Taken, now on Trades, opens it on Trades and needs nothing more', () => {
    const box = alertBox({monitor: monitor([idea], [held]), now: NOW});
    expect(box.items).toHaveLength(1);
    expect(box.items[0]).toMatchObject({word: 'TAKEN', tier: 'ok', desk: false, trade: '/personal-trades?trade=P1', segment: 'options'});
    expect(box.items[0].line).toBe('Taken, now on Trades.');
    expect(box.needYou).toBe(0);
  });
  it('the idea alert gone from the list (cleared when taken): the taken row stays for the day', () => {
    const box = alertBox({monitor: monitor([], [held]), now: NOW});
    expect(box.items.map((i) => [i.id, i.word])).toEqual([['taken:i1', 'TAKEN']]);
    expect(alertBox({monitor: monitor([], [held]), now: NOW + 86400000}).items).toEqual([]);   // next day: not repeated
  });
  it('an idea nobody took still asks you to decide on the Desk', () => {
    const box = alertBox({monitor: monitor([idea], []), now: NOW});
    expect(box.items[0]).toMatchObject({word: 'NEW IDEA', desk: true});
    expect(box.needYou).toBe(1);
  });
});