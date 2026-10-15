// 8 Oct 2026 ("position prices lag"): Personal trades v2 shows the Tracker's live price (Kite stream tick) every 1 s
// while a position is open, or the REST snapshot labelled delayed; the age counts up between reads.
import {describe, expect, it} from 'vitest';
import {hasOpenPosition, LIVE_PRICES_MS, livePriceLine, mergeLivePrices} from '../components/personal-v2/live-prices';

const body = {items: [{id: 'p1', status: 'OPEN', quantity: 75, ltp: 160, pnl: 100, unrealised: 100},
  {id: 'c1', status: 'CLOSED', quantity: 0, ltp: 99, pnl: 5}], quote: {state: 'LIVE', label: 'live'}};

describe('live position prices', () => {
  it('polls at 1 s only while a position is open', () => {
    expect(LIVE_PRICES_MS).toBe(1000);
    expect(hasOpenPosition(body)).toBe(true);
    expect(hasOpenPosition({items: [body.items[1]]})).toBe(false);
  });

  it('merges the live LTP and P&L into open rows only; unknown P&L never overwrites', () => {
    const live = {items: [{id: 'p1', ltp: 170.5, pnl: 787.5, unrealised: 787.5, source: 'KITE_WS_TICK', delayed: false},
      {id: 'c1', ltp: 1, pnl: 1}], quote: {state: 'LIVE', source: 'KITE_WS', label: 'live · Kite stream'}};
    const out = mergeLivePrices(body, live);
    expect(out.items[0]).toMatchObject({ltp: 170.5, pnl: 787.5, price_source: 'KITE_WS_TICK', price_delayed: false});
    expect(out.items[1].ltp).toBe(99);
    expect(out.quote.source).toBe('KITE_WS');
    const unknown = mergeLivePrices(body, {items: [{id: 'p1', ltp: 150, pnl: null, delayed: true}]});
    expect(unknown.items[0]).toMatchObject({ltp: 150, pnl: 100, price_delayed: true});
    expect(mergeLivePrices(body, null)).toBe(body);
  });

  it('labels live vs delayed with an age that counts up', () => {
    const t = 1_000_000;
    const live = {receivedAt: t, items: [{id: 'p1', ltp: 1, age_seconds: 0.4, delayed: false}],
      quote: {state: 'LIVE', label: 'live · Kite stream', delayed: false}};
    expect(livePriceLine(live, t + 1500)).toEqual({delayed: false, stale: false, text: 'Prices: live · Kite stream · 1.9 s'});
    const down = {receivedAt: t, items: [{id: 'p1', ltp: 1, age_seconds: 4, delayed: true}],
      quote: {state: 'LIVE', delayed: true, label: 'delayed · Kite positions snapshot (live stream down)'}};
    const line = livePriceLine(down, t + 8000);
    expect(line.delayed).toBe(true);
    expect(line.text).toBe('Prices: delayed · Kite positions snapshot (live stream down) · 12 s');
    expect(livePriceLine({items: [{id: 'p1', ltp: 1, age_seconds: 900}], quote: {state: 'MARKET_CLOSED'}}, t).text)
      .toBe('Prices: market closed · last price at close');
  });
});


describe('T-799 future source clocks', () => {
  it('clamps a signed source age and explains the skew without hiding stale/delayed flags', () => {
    const live = {receivedAt: 1000000, items: [{age_seconds: -6, delayed: true}], quote: {state: 'STALE', label: 'delayed'}};
    expect(livePriceLine(live, 1000000)).toEqual({delayed: true, stale: true, text: 'Prices: delayed · 0 s', title: 'source clock ahead of this PC by 6 s'});
    expect(livePriceLine(live, 1002000).title).toBe('source clock ahead of this PC by 4 s');
    expect(livePriceLine(live, 1007000).title).toBeUndefined();
    expect(livePriceLine(live, 1007000).text).toBe('Prices: delayed · 1.0 s');
    expect(livePriceLine({items: [{}]}, 1000000).text).not.toContain('0 s');
  });
  it('explains a future exchange timestamp beside the row price', async () => {
    const {positionPriceStatus} = await import('../components/personal-v2/live-prices.js');
    const {sourceClockSkewTitle} = await import('../lib/ist-format.js');
    const now = Date.parse('2026-10-15T07:00:00Z');
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK', price_at: '2026-10-15T07:00:06Z'}, {stream: {connected: true}}, now))
      .toEqual({delayed: false, text: 'last exchange update 0 s ago · stream live', title: 'source clock ahead of this PC by 6 s'});
    expect(sourceClockSkewTitle(-0.1)).toBe('source clock ahead of this PC by 1 s');
    expect(sourceClockSkewTitle(NaN)).toBeUndefined();
    expect(sourceClockSkewTitle(0)).toBeUndefined();
  });
});
