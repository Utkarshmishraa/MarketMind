// 8 Oct 2026 ("position prices lag"): an open position's price word (lib/live-prices.js positionPriceStatus, Charts and
// the contract quick view): the Tracker's live price (Kite stream tick) or the REST snapshot labelled delayed, with its age.
import {describe, expect, it} from 'vitest';
import priceWords from '../lib/position-price-word.js';

describe('T-799 future source clocks', () => {
  it('explains a future exchange timestamp beside the row price', async () => {
    const {positionPriceStatus} = await import('../lib/live-prices.js');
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
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    const {trackerPriceWord} = priceWords;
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
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    expect(positionPriceStatus({price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade', price_at: ago(200), price_stale: true}, connected, now))
      .toEqual({text: 'STALE · 3 min old', delayed: true, stale: true});
    // the positions read's own price block is read when the 1 s feed has not merged yet
    expect(positionPriceStatus({price: {source: 'KITE_WS_TICK', state: 'live', price_at: ago(90), stale: true, label: 'live · Kite stream'}}, connected, now).text)
      .toBe('STALE · 1 min old');   // T-2507 C: the shared age format floors (lib/ui-core/age.js durationText)
  });
  it('after the close the word is market closed with the time the stream tick traded', async () => {
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    const closedAt = '2026-10-23T09:59:58Z';   // 15:29:58 IST
    const later = Date.parse('2026-10-23T14:00:00Z');
    const out = positionPriceStatus({price_source: 'KITE_WS_TICK_OLD', price_state: 'market closed', price_at: closedAt,
      price_label: 'last price 15:29 (market closed)'}, {state: 'LIVE', stream: {connected: true}}, later);
    expect(out).toMatchObject({text: 'market closed · traded 15:29', delayed: false, closed: true});
  });
});

// Batch 2 review #2: old trackerPriceWord trusted the Tracker's 'live' word alone. When the 1 s /prices poll stops
// answering, mergeLivePrices keeps the last answer (price_state 'live') and the row said "live" forever while price_at
// aged (the age only in the tooltip). Now 'live' stands only while that answer is fresh (LIVE_WORD_MAX_S); after that the
// row reads 'last trade' with its age. A frozen feed and a moving fixed clock; SIMULATED rows.
describe('a frozen price feed never reads live', () => {
  const t0 = Date.parse('2026-10-23T05:00:00Z');   // 10:30 IST
  const frozen = {quote: {state: 'LIVE', stream: {connected: true}}};
  // the open row as the price feed leaves it: the Tracker's word and price time, and when this tab received that answer
  const rowAt = answeredAt => ({id: 'p1', status: 'OPEN', quantity: 75, ltp: 161, price_source: 'KITE_WS_TICK', price_state: 'live',
    price_at: new Date(t0 - 1000).toISOString(), price_stale: false, price_answered_at: answeredAt});
  it('live while the answer is fresh, last trade with its age once the feed stops answering', async () => {
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    const {trackerPriceWord, LIVE_WORD_MAX_S} = priceWords;
    const row = rowAt(t0);
    expect(positionPriceStatus(row, frozen.quote, t0).text).toBe('live');
    expect(positionPriceStatus(row, frozen.quote, t0 + LIVE_WORD_MAX_S * 1000).text).toBe('live');
    expect(trackerPriceWord(row, t0 + (LIVE_WORD_MAX_S + 1) * 1000)).toBe('last trade');
    expect(positionPriceStatus(row, frozen.quote, t0 + 119_000)).toMatchObject({text: 'last trade · 2 min old', delayed: false});
  });
  it('a live price whose exchange time is old still reads live while the 1 s feed keeps answering', async () => {
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    const later = t0 + 30_000;   // the poll answered at `later`; the contract's own tick is 31 s old
    const row = rowAt(later);
    expect(positionPriceStatus(row, frozen.quote, later + 1000).text).toBe('live');
  });
  it('without a feed answer time the price time decides (positions read, chart, quick view)', async () => {
    const {trackerPriceWord} = priceWords;
    const leg = {price: {state: 'live', price_at: new Date(t0 - 2000).toISOString()}};
    expect(trackerPriceWord(leg, t0)).toBe('live');
    expect(trackerPriceWord(leg, t0 + 60_000)).toBe('last trade');
    expect(trackerPriceWord({price: {state: 'live'}}, t0)).toBe('last trade');   // no time at all: not vouched for
  });
  it('T-1311: the chart position price uses its Tracker source word and 40 s exchange age', async () => {
    const {positionPriceStatus} = await import('../lib/live-prices.js');
    const now = Date.parse('2026-10-08T11:41:58+05:30');
    const row = {price_source: 'KITE_WS_TICK_LAST', price_state: 'last trade',
      price_at: new Date(now - 40_000).toISOString(), price_stale: false, price_delayed: false};
    expect(positionPriceStatus(row, {state: 'LIVE', stream: {connected: true}}, now))
      .toMatchObject({delayed: false, text: 'last trade · 40 s old'});
  });
});
