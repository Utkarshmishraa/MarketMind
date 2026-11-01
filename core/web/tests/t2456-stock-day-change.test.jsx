// T-2456 part 2: a stock on the Options page shows its day change. Old code: a stock's page showed no price or change at
// all (lib/market-day.js had no stock reading and the market-data relay refused /market/quotes). Now ONE quote read
// (market-data's NSE batch, stream first) through the read-only relay, worded by the shared move format with the price's
// own time. SIMULATED quote bodies; no network.
import {describe, expect, it} from 'vitest';
import {stockDayChange} from '../lib/market-day.js';
import {insightRelayPath} from '../components/market-insight/lib/relay-paths.js';
import {stockQuoteUrl} from '../components/market-insight/research-model.js';

const body = (q, extra = {}) => ({quotes: {'NSE:RELIANCE': q}, feeds: {}, pending: [], missing: [], ...extra});
const QUOTE = {last_price: 1402.5, net_change: 12.3, ohlc: {open: 1391, high: 1405, low: 1388, close: 1390.2},
  timestamp: '2026-11-02T11:05:30+05:30', feed: 'KITE_WEBSOCKET'};

describe('T-2456 a stock day change on Options', () => {
  it('reads the price, the change since the previous close and its time in the shared move format', () => {
    const v = stockDayChange(body(QUOTE), 'reliance', {open: true});
    expect(v.price).toBe(1402.5);
    expect(v.pts).toBe(12.3);
    expect(v.pct).toBeCloseTo(0.8848, 3);
    expect(v.text).toBe('1,402.50 · ▲ +0.88% (+12.30) today · as of 11:05');
  });

  it('off-market the same answer is the last trade; a fall reads with a true minus', () => {
    const v = stockDayChange(body({...QUOTE, last_price: 1380, net_change: -10.2}), 'RELIANCE', {open: false});
    expect(v.text).toBe('1,380.00 · ▼ −0.73% (−10.20) today · last trade 11:05');
  });

  it('never invents a change: no quote, no close or no price is Not available with the reason', () => {
    expect(stockDayChange(null, 'RELIANCE')).toBeNull();
    expect(stockDayChange({quotes: {}, pending: ['NSE:RELIANCE']}, 'RELIANCE')).toMatchObject({reason: 'the price is still being fetched'});
    expect(stockDayChange({quotes: {}, pending: []}, 'RELIANCE')).toMatchObject({reason: 'market data has no quote for this stock'});
    expect(stockDayChange(body({...QUOTE, ohlc: {}}), 'RELIANCE')).toMatchObject({reason: 'no previous close in the quote'});
    expect(stockDayChange(body({...QUOTE, last_price: 0}), 'RELIANCE')).toMatchObject({reason: 'no last price in the quote'});
    // without Kite's net_change the change is last minus the previous close
    expect(stockDayChange(body({...QUOTE, net_change: undefined}), 'RELIANCE').pts).toBeCloseTo(12.3, 6);
  });

  it('is ONE read of one NSE stock through the read-only relay; nothing else passes', () => {
    expect(stockQuoteUrl('reliance')).toBe('/api/market-data/market/quotes?symbols=NSE%3ARELIANCE');
    expect(insightRelayPath(['market', 'quotes'], '?symbols=NSE%3ARELIANCE')).toBe('/api/market/quotes?symbols=NSE%3ARELIANCE');
    expect(insightRelayPath(['market', 'quotes'], '?symbols=NSE%3AM%26M')).toBe('/api/market/quotes?symbols=NSE%3AM%26M');
    // one symbol only, NSE only, no free text
    expect(insightRelayPath(['market', 'quotes'], '?symbols=NSE%3AA&symbols=NSE%3AB')).toBe('/api/market/quotes?symbols=NSE%3AA');
    expect(insightRelayPath(['market', 'quotes'], '?symbols=NFO%3ANIFTY26NOV24500CE')).toBe('/api/market/quotes');
    expect(insightRelayPath(['market', 'quotes'], '?symbols=NSE%3Arm%20-rf')).toBe('/api/market/quotes');
  });
});
