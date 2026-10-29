// T-1928 (live 28-29 Oct: reads the services answer in 0.7 s took 3.6 s in the browser): the app is served over HTTP/1.1,
// 6 connections to it for all of a browser's tabs, and each price-stream caller held one open (the Charts page two: the
// main chart and the paired pane; every quick view one more). One stream per tab now carries every caller's symbols.
// Mocked EventSource, fake timers; every price is SIMULATED.
import {afterEach, beforeEach, describe, expect, it, vi} from 'vitest';
import {priceStreamKey, subscribeLivePricesStream} from '../lib/api-client.js';

let streams;
class MockEventSource {
  static CLOSED = 2;
  constructor(url) { this.url = url; this.readyState = 0; this.closed = false; this.close = vi.fn(() => { this.closed = true; }); streams.push(this); }
}
const open = () => streams.filter(s => !s.closed);
const send = (es, packet) => es.onmessage({data: JSON.stringify(packet)});
const symbolsOf = es => decodeURIComponent(es.url.split('?symbols=')[1] || '').split(',').sort();

beforeEach(() => {
  streams = [];
  vi.useFakeTimers();
  vi.stubGlobal('EventSource', MockEventSource);
  vi.stubGlobal('window', {});
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });

describe('T-1928: one price stream per tab', () => {
  it('the Charts page pair (main chart + paired pane) holds ONE connection with both symbols; each caller gets its own prices', async () => {
    const chart = vi.fn(), pane = vi.fn();
    const a = subscribeLivePricesStream(chart, ['NFO:RELIANCE26NOV1200CE']);
    const b = subscribeLivePricesStream(pane, ['NSE:RELIANCE']);
    await Promise.resolve();               // one reopen for the burst
    expect(open()).toHaveLength(1);        // old code: 2 open connections
    expect(symbolsOf(open()[0])).toEqual(['NFO:RELIANCE26NOV1200CE', 'NSE:RELIANCE']);
    send(open()[0], {source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [
      {symbol: 'RELIANCE26NOV1200CE', exchange: 'NFO', ltp: 41.5}, {symbol: 'RELIANCE', exchange: 'NSE', ltp: 1402}]});
    expect(chart).toHaveBeenLastCalledWith({source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [{symbol: 'RELIANCE26NOV1200CE', exchange: 'NFO', ltp: 41.5}]});
    expect(pane).toHaveBeenLastCalledWith({source: 'KITE_WEBSOCKET', ws: {connected: true}, prices: [{symbol: 'RELIANCE', exchange: 'NSE', ltp: 1402}]});
    a.close();
    expect(open()).toHaveLength(1);        // the pane still listens
    b.close();
    expect(open()).toHaveLength(0);        // the last caller closes the stream
  });

  it('a caller whose symbols the stream already has adds no connection and gets their last price at once', async () => {
    const first = vi.fn(), quick = vi.fn();
    const a = subscribeLivePricesStream(first, ['NSE:NIFTY']);
    send(open()[0], {source: 'KITE_SNAPSHOT', market: 'CLOSED', ws: null, prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 25010, isSnapshot: true}]});
    const b = subscribeLivePricesStream(quick, ['NIFTY']);   // a bare symbol is the server's NSE:NIFTY
    await vi.advanceTimersByTimeAsync(0);
    expect(streams).toHaveLength(1);
    expect(quick).toHaveBeenCalledWith({source: 'KITE_SNAPSHOT', market: 'CLOSED', ws: null, prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 25010, isSnapshot: true}]});
    a.close(); b.close();
  });

  it('a lost stream tells every caller and reopens once with backoff; a closed caller gets nothing more', async () => {
    const one = vi.fn(), two = vi.fn();
    const a = subscribeLivePricesStream(one, ['NSE:NIFTY']);
    const b = subscribeLivePricesStream(two, ['NSE:BANKNIFTY']);
    await Promise.resolve();
    const es = open()[0];
    es.readyState = MockEventSource.CLOSED;
    es.onerror();
    expect(one).toHaveBeenLastCalledWith(expect.objectContaining({error: 'ticker_stream_unavailable'}));
    expect(two).toHaveBeenLastCalledWith(expect.objectContaining({error: 'ticker_stream_unavailable'}));
    vi.advanceTimersByTime(1000);
    expect(open()).toHaveLength(1);
    expect(symbolsOf(open()[0])).toEqual(['NSE:BANKNIFTY', 'NSE:NIFTY']);
    a.close();
    one.mockClear();
    send(open()[0], {source: 'KITE_WEBSOCKET', prices: [{symbol: 'NIFTY', exchange: 'NSE', ltp: 1}]});
    expect(one).not.toHaveBeenCalled();
    b.close();
  });

  it('more symbols than the server takes in one stream (50) open a second stream, never a refused one', async () => {
    const subs = Array.from({length: 51}, (_, i) => subscribeLivePricesStream(() => {}, [`NSE:S${i}`]));
    await Promise.resolve();
    expect(open()).toHaveLength(2);
    expect(open().every(es => symbolsOf(es).length <= 50)).toBe(true);
    subs.forEach(s => s.close());
    expect(open()).toHaveLength(0);
  });

  it('reads a requested symbol as the server does', () => {
    expect(priceStreamKey('nifty')).toBe('NSE:NIFTY');
    expect(priceStreamKey('NIFTY26N0425200CE')).toBe('NFO:NIFTY26N0425200CE');
    expect(priceStreamKey('RELIANCE', 'nse')).toBe('NSE:RELIANCE');
    expect(priceStreamKey('BFO:SENSEX')).toBe('BFO:SENSEX');
  });
});
