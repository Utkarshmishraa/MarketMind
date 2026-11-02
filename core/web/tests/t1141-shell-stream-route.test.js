// T-1141: the top bar's WS pill reads the signal engine's /health through /api/shell/stream (read-only, nothing secret).
// T-2523: while the feed project rests the name `collector` does not resolve, and Node's getaddrinfo lookup hung ~4 s on
// a thread-pool thread for every poll. The probe looks the name up with c-ares first (a fake here), keeps its answer
// briefly and runs one probe at a time. Old code fails: it fetched on every call (two GETs = two fetches) and had no
// name check (an unknown name waited the 3 s limit).
import { afterEach, describe, expect, it, vi } from 'vitest';
import { GET } from '../app/api/shell/stream/route.js';
import { STREAM_MEMO_MS, streamReader } from '../app/api/shell/stream/probe.js';
import { wsView } from '../components/shell/ws-view.js';

afterEach(() => { vi.unstubAllGlobals(); vi.unstubAllEnvs(); });

const engine = body => vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => body });
const reader = (resolve4 = vi.fn().mockResolvedValue(['172.23.0.7'])) => {
  const clock = { t: Date.parse('2026-10-31T20:00:00+05:30') };
  return { clock, resolve4, read: streamReader({ resolve4, now: () => clock.t }) };
};

describe('/api/shell/stream', () => {
  it('passes the engine WebSocket state, symbols and last-tick age, rounded', async () => {
    const fetchMock = engine({ status: 'ok', ws: { state: 'connected', connections: 1 }, symbols: { subscribed: 212, ticking: 198 }, last_tick_age_s: 1.6 });
    vi.stubGlobal('fetch', fetchMock);
    const body = await (await GET()).json();
    expect(String(fetchMock.mock.calls[0][0])).toMatch(/\/health$/);
    expect(body).toEqual({ state: 'connected', connected: true, connections: 1, subscribed: 212, ticking: 198, lastTickAgeS: 2, engine: 'ok',
      engineReason: null });
    // T-2523: the answer is kept briefly: a second GET right after reads nothing new (old code: a second fetch)
    expect(await (await GET()).json()).toEqual(body);
    expect(fetchMock).toHaveBeenCalledTimes(1);
  });

  it('an engine that answers badly or not at all reads as unreadable, never as connected', async () => {
    const r = reader();
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({}) }));
    expect(await r.read()).toEqual({ state: 'unreadable', reason: 'signal engine HTTP 503' });
    r.clock.t += STREAM_MEMO_MS;
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(Object.assign(new Error('t'), { name: 'TimeoutError' })));
    expect(await r.read()).toEqual({ state: 'unreadable', reason: 'signal engine did not answer in 3 s' });
    r.clock.t += STREAM_MEMO_MS;
    vi.stubGlobal('fetch', engine({ ws: { state: 'reconnecting' } }));
    expect((await r.read()).connected).toBe(false);
  });

  it('T-2669: a DEGRADED engine says why; a READY one carries no reason', async () => {
    const r = reader();
    vi.stubGlobal('fetch', engine({ status: 'DEGRADED', reason: 'DATA_GAP: 1 symbols (NIFTY 50)', ws: { state: 'connected' } }));
    expect((await r.read()).engineReason).toBe('DATA_GAP: 1 symbols (NIFTY 50)');   // old code: no reason at all
    r.clock.t += STREAM_MEMO_MS;
    vi.stubGlobal('fetch', engine({ status: 'READY', reason: 'OK', ws: { state: 'connected' } }));
    expect((await r.read()).engineReason).toBeNull();
    const view = wsView({ state: 'connected', connected: true, subscribed: 223, engine: 'DEGRADED', engineReason: 'DATA_GAP: 1 symbols (NIFTY 50)' });
    expect(view.title).toContain('engine degraded: DATA_GAP: 1 symbols (NIFTY 50)');
  });

  it('T-2123: a 503 with the engine capture body (ticker down, e.g. before the Kite login) is a state, not unreadable', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({ ok: false, status: 503, json: async () => ({ status: 'ok',
      ws: { state: 'disconnected' }, capture: { healthy: false } }) }));
    const body = await reader().read();
    expect(body.state).toBe('disconnected');
    expect(body.connected).toBe(false);
  });
});

describe('T-2523: a resting collector is answered at once, one probe at a time', () => {
  it('a collector name that does not resolve (its project is stopped) answers at once and never starts fetch', async () => {
    vi.stubEnv('COLLECTOR_INTERNAL_URL', 'http://collector:8005');
    const fetchMock = vi.fn();
    vi.stubGlobal('fetch', fetchMock);
    const r = reader(vi.fn().mockRejectedValue(Object.assign(new Error('queryA ETIMEOUT collector'), { code: 'ETIMEOUT' })));
    expect(await r.read()).toEqual({ state: 'unreadable', reason: 'signal engine not running (the name collector does not resolve)' });
    expect(r.resolve4).toHaveBeenCalledWith('collector');
    expect(fetchMock).not.toHaveBeenCalled();   // no getaddrinfo lookup holding a thread-pool thread
  });

  it('a running collector is looked up, then read; an IP or localhost needs no lookup', async () => {
    vi.stubEnv('COLLECTOR_INTERNAL_URL', 'http://collector:8005');
    const fetchMock = engine({ ws: { state: 'connected' } });
    vi.stubGlobal('fetch', fetchMock);
    const r = reader();
    expect((await r.read()).connected).toBe(true);
    expect(String(fetchMock.mock.calls[0][0])).toBe('http://collector:8005/health');
    vi.stubEnv('COLLECTOR_INTERNAL_URL', 'http://127.0.0.1:8005');
    const local = reader();
    expect((await local.read()).connected).toBe(true);
    expect(local.resolve4).not.toHaveBeenCalled();
  });

  it('keeps the last answer briefly and runs one probe for callers that arrive together', async () => {
    let answer;
    const fetchMock = vi.fn(() => new Promise((ok) => { answer = ok; }));
    vi.stubGlobal('fetch', fetchMock);
    const r = reader();
    const both = Promise.all([r.read(), r.read()]);
    await vi.waitFor(() => expect(fetchMock).toHaveBeenCalledTimes(1));
    answer({ ok: true, status: 200, json: async () => ({ ws: { state: 'connected' } }) });
    const [a, b] = await both;
    expect(a).toEqual(b);
    r.clock.t += STREAM_MEMO_MS - 1;
    await r.read();
    expect(fetchMock).toHaveBeenCalledTimes(1);   // still kept
    r.clock.t += 1;
    vi.stubGlobal('fetch', engine({ ws: { state: 'reconnecting' } }));
    expect((await r.read()).state).toBe('reconnecting');   // old enough: read again
  });
});
