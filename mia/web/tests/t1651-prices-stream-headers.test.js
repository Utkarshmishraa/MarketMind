// T-1651 follow-up: the live-price event stream says no-transform, so Next's response compression never gzips it and
// holds every message until the stream ends (the way the decisions stream was held through the proxy, 24 Oct).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from '../app/api/zerodha/prices/stream/route.js';

afterEach(() => vi.unstubAllGlobals());

const request = () => new Request('http://localhost/api/zerodha/prices/stream?symbols=NSE:INFY');

describe('/api/zerodha/prices/stream headers', () => {
  it('a live stream is text/event-stream with Cache-Control no-cache, no-transform', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue(new Response('data: {}\n\n')));
    const res = await GET(request());
    expect(res.headers.get('content-type')).toBe('text/event-stream');
    expect(res.headers.get('cache-control')).toBe('no-cache, no-transform');
    expect(res.headers.get('x-accel-buffering')).toBe('no');
  });
  it('the 503 answer when the server is unreachable says no-transform too', async () => {
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    const res = await GET(request());
    expect(res.status).toBe(503);
    expect(res.headers.get('cache-control')).toBe('no-cache, no-transform');
  });
});
