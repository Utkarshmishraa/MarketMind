// 8 Oct 2026 ("position prices lag"): Personal trades shows the Tracker's live price (Kite stream tick) every 1 s
// while a position is open, or the REST snapshot labelled delayed; the age counts up between reads.
import {describe, expect, it} from 'vitest';
import {hasOpenPosition, LIVE_PRICES_MS, livePriceLine, mergeLivePrices} from '../components/personal/live-prices';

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
    const {positionPriceStatus} = await import('../components/personal/live-prices.js');
    const {sourceClockSkewTitle} = await import('../lib/ist-format.js');
    const now = Date.parse('2026-10-15T07:00:00Z');
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK', price_state: 'live', price_at: '2026-10-15T07:00:06Z'}, {stream: {connected: true}}, now))
      .toEqual({delayed: false, text: 'live', title: 'source clock ahead of this PC by 6 s'});
    expect(sourceClockSkewTitle(-0.1)).toBe('source clock ahead of this PC by 1 s');
    expect(sourceClockSkewTitle(NaN)).toBeUndefined();
    expect(sourceClockSkewTitle(0)).toBeUndefined();
  });
});

// T-1720 (T-1523): the row word is the Tracker's one price-state word (live_ticks.position_price `state`, the 1 s feed's
// price_state), the same word the Desk and the Contract quick view show. Old code: a local wording per source ("last
// exchange update N s ago · stream live", "last trade N s ago · no trade since", "delayed · last stream tick ..."). The
// server's stale flag still wins in session. SIMULATED rows, fixed clock.
describe('T-1720 the position price word is the Tracker word', () => {
  const now = Date.parse('2026-10-23T05:00:00Z');   // 10:30 IST (fixed clock)
  const ago = s => new Date(now - s * 1000).toISOString();
  const connected = {state: 'LIVE', stream: {connected: true}};
  it('one word per Tracker state, the age when not live, the full label as the title', async () => {
    const {positionPriceStatus, trackerPriceWord} = await import('../components/personal/live-prices.js');
    const old = {price_source: 'KITE_WS_TICK_OLD', price_state: 'delayed', price_at: ago(300), price_stale: false,
      price_label: 'delayed · last Kite stream tick 10:25:00 (contract not held on the stream)'};
    expect(positionPriceStatus(old, connected, now)).toEqual(
      {text: 'delayed · 5 min old', delayed: true, title: old.price_label});
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: ago(40), price_stale: false}, connected, now).text)
      .toBe('last trade · 40 s old');
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK', price_state: 'live', price_at: ago(1), price_stale: false}, connected, now).text)
      .toBe('live');
    // the word comes from the Tracker, never from the source: a source without a word is not reported, not guessed
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK', price_at: ago(1)}, connected, now).text).toBe('price state not reported');
    // the 1 s feed's word (merged as price_state) wins over the positions read's block
    expect(trackerPriceWord({price_state: 'last trade', price: {state: 'live'}})).toBe('last trade');
    expect(trackerPriceWord({price: {state: 'delayed'}})).toBe('delayed');
  });
  it('the server stale flag wins over the word', async () => {
    const {positionPriceStatus} = await import('../components/personal/live-prices.js');
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: ago(200), price_stale: true}, connected, now))
      .toEqual({text: 'STALE · 3 min old', delayed: true, stale: true});
    // the positions read's own price block is read when the 1 s feed has not merged yet
    expect(positionPriceStatus({price: {source: 'KITE_WS_TICK', state: 'live', price_at: ago(90), stale: true, label: 'live · Kite stream'}}, connected, now).text)
      .toBe('STALE · 90 s old');
  });
  it('after the close the word is market closed with the last price time', async () => {
    const {positionPriceStatus} = await import('../components/personal/live-prices.js');
    const closedAt = '2026-10-23T09:59:58Z';   // 15:29:58 IST
    const later = Date.parse('2026-10-23T14:00:00Z');
    const out = positionPriceStatus({price_source: 'KITE_WS_TICK_OLD', price_state: 'market closed', price_at: closedAt,
      price_label: 'last price 15:29 (market closed)'}, {state: 'LIVE', stream: {connected: true}}, later);
    expect(out).toMatchObject({text: expect.stringMatching(/^market closed · last price 15:29/), delayed: false, closed: true});
  });
  it('merges the Tracker word with the live price', () => {
    const body1 = {items: [{id: 'p1', status: 'OPEN', quantity: 75, ltp: 160}], quote: {state: 'LIVE'}};
    const live = {items: [{id: 'p1', ltp: 161, source: 'KITE_WS_TICK_LAST', price_state: 'last trade'}], quote: {state: 'LIVE'}};
    expect(mergeLivePrices(body1, live).items[0]).toMatchObject({price_state: 'last trade'});
  });
  it('merges the server stale flag and label, and a stale position makes the strip STALE', () => {
    const body1 = {items: [{id: 'p1', status: 'OPEN', quantity: 75, ltp: 160}], quote: {state: 'LIVE'}};
    const live = {receivedAt: now, items: [{id: 'p1', ltp: 161, age_seconds: 200, source: 'KITE_WS_TICK_OLD', delayed: true, stale: true,
      price_label: 'delayed · last Kite stream tick 10:26:40 (live stream down)'}], quote: {state: 'LIVE', label: 'live · Kite stream', delayed: false}};
    expect(mergeLivePrices(body1, live).items[0]).toMatchObject({price_stale: true, price_label: live.items[0].price_label});
    expect(livePriceLine(live, now)).toMatchObject({stale: true, delayed: true});
    expect(livePriceLine(live, now).text).not.toMatch(/live · Kite stream/);
  });
});
