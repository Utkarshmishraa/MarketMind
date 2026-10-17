// T-425 (dummy-data audit item 18): Athena offline gives UNAVAILABLE with a reason and null counts, never zeros.
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from '../app/api/zerodha/candles/integrity/route.js';

const req = () => new Request('http://127.0.0.1:3000/api/zerodha/candles/integrity?sample=20');
afterEach(() => vi.unstubAllGlobals());

describe('candles integrity route fallbacks', () => {
  it('a rejected fetch is UNAVAILABLE: MarketMind server unreachable', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('fetch failed'); }));
    const body = await (await GET(req())).json();
    expect(body).toMatchObject({ status: 'UNAVAILABLE', reason: 'MarketMind server unreachable', offline: true, symbols: [] });
    expect(body.totalSymbolsOnDisk).toBeNull();
    expect(body.averageQuality).toBeNull();
  });
  it('a 503 is UNAVAILABLE with the HTTP status', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => new Response('{}', { status: 503 })));
    const body = await (await GET(req())).json();
    expect(body).toMatchObject({ status: 'UNAVAILABLE', reason: 'HTTP 503 from the MarketMind server' });
    expect(body.sampleSize).toBeNull();
  });
});
