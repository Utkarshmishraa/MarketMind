// T-1141: the top bar's WS pill reads the signal engine's /health through /api/shell/stream (read-only, nothing secret).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from '../app/api/shell/stream/route.js';

afterEach(() => vi.unstubAllGlobals());

describe('/api/shell/stream', () => {
  it('passes the engine WebSocket state, symbols and last-tick age, rounded', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ status: 'ok', ws: { state: 'connected', connections: 1 },
      symbols: { subscribed: 212, ticking: 198 }, last_tick_age_s: 1.6 }) });
    vi.stubGlobal('fetch', fetchMock);
    const body = await (await GET()).json();
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/health$/);
    expect(body).toEqual({ state: 'connected', connected: true, connections: 1, subscribed: 212, ticking: 198, lastTickAgeS: 2, engine: 'ok' });
  });
  it('an engine that answers badly or not at all reads as unreadable, never as connected', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) }));
    expect(await (await GET()).json()).toEqual({ state: 'unreadable', reason: 'signal engine HTTP 503' });
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(Object.assign(new Error('t'), { name: 'TimeoutError' })));
    expect(await (await GET()).json()).toEqual({ state: 'unreadable', reason: 'signal engine did not answer in 3 s' });
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ ws: { state: 'reconnecting' } }) }));
    expect((await (await GET()).json()).connected).toBe(false);
  });
  it('T-2123: a 503 with the engine capture body (ticker down, e.g. before the Kite login) is a state, not unreadable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ status: 'ok',
      ws: { state: 'disconnected' }, capture: { healthy: false } }) }));
    const body = await (await GET()).json();
    expect(body.state).toBe('disconnected');
    expect(body.connected).toBe(false);
  });
});
