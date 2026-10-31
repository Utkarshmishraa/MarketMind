// 24 Oct client precheck (T-1431 / T-1594 browser specs failed after the one client data layer, T-586/T-1565):
// (1) the hub aged its kept answers with Date.now(), so a wall clock that stands still (a fixed test clock) or steps back
//     (an NTP correction) kept every answer, a failed read too, "fresh" for ever and no re-read reached the backend;
// (2) a write's follow-up re-read (React Query invalidate after a Day review mark) got the hub's answer from BEFORE the
//     write, so the saved mark vanished from the card again.
// Both fail on the old code. Fake window, fake fetch; SIMULATED payloads only.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {createDataHub, getDataHub, hubClock, resetDataHub} from '../lib/data-hub';
import {backendFetch, BACKEND_WRITE_EVENT} from '../lib/api-client';

afterEach(() => { resetDataHub(); vi.unstubAllGlobals(); vi.useRealTimers(); });

describe('the data hub clock', () => {
  it('only moves forward: a wall clock that stands still does not keep an answer fresh for ever', async () => {
    let mono = 0;
    const win = {performance: {timeOrigin: 1_700_000_000_000, now: () => mono}};
    vi.spyOn(Date, 'now').mockReturnValue(1_600_000_000_000);       // a fixed wall clock (Playwright clock.setFixedTime)
    const now = hubClock(win);
    let n = 0;
    const fetch = async () => { n += 1; return new Response(JSON.stringify({detail: 'SIMULATED busy'}), {status: 503, headers: {'content-type': 'application/json'}}); };
    const hub = createDataHub({fetch, document: null, setTimeout, clearTimeout, setInterval, clearInterval, now});
    await expect(hub.read('/mia-backend/orchestrator/api/orchestrator/config-context', {maxAgeMs: 8_000})).rejects.toThrow('HTTP 503');
    await expect(hub.read('/mia-backend/orchestrator/api/orchestrator/config-context', {maxAgeMs: 8_000})).rejects.toThrow('HTTP 503');
    expect(n).toBe(1, 'inside the period the kept failure answers');
    mono += 10_000;                                                  // the 10 s re-read
    await expect(hub.read('/mia-backend/orchestrator/api/orchestrator/config-context', {maxAgeMs: 8_000})).rejects.toThrow('HTTP 503');
    expect(n).toBe(2, 'the re-read after the period is a request (the old Date.now clock: still 1)');
    hub.close();
    vi.restoreAllMocks();
  });

  it('falls back to Date.now without a performance clock', () => {
    expect(hubClock(null)()).toBeGreaterThan(0);
  });
});

describe('a write drops the kept answers', () => {
  it('after a POST the backend accepted, the next poll read is a request, not the answer from before the write', async () => {
    const win = new EventTarget();
    Object.assign(win, {location: {origin: 'http://app.test', pathname: '/paper-ledger'}, performance: globalThis.performance,
      setTimeout, clearTimeout, setInterval, clearInterval});
    vi.stubGlobal('window', win);
    vi.stubGlobal('document', {visibilityState: 'visible', addEventListener() {}, removeEventListener() {}});
    let marks = 0;
    const calls = [];
    vi.stubGlobal('fetch', async (url, init = {}) => {
      calls.push(`${(init.method || 'GET').toUpperCase()} ${url}`);
      if ((init.method || 'GET').toUpperCase() === 'POST') { marks += 1; return new Response('{"ok":true}', {headers: {'content-type': 'application/json'}}); }
      return new Response(JSON.stringify({marks}), {headers: {'content-type': 'application/json'}});
    });
    const writes = [];
    win.addEventListener(BACKEND_WRITE_EVENT, () => writes.push(1));
    const hub = getDataHub();
    const URL = '/mia-backend/orchestrator/api/orchestrator/day-review';
    expect(await hub.read(URL, {maxAgeMs: 240_000})).toEqual({marks: 0});
    expect(await hub.read(URL, {maxAgeMs: 240_000})).toEqual({marks: 0});   // the kept answer inside the period
    await backendFetch(`${URL}/feedback`, {method: 'POST', body: '{}'});
    expect(writes).toHaveLength(1);
    expect(await hub.read(URL, {maxAgeMs: 240_000})).toEqual({marks: 1}, 'the old code returned the answer from before the write');
    expect(calls.filter(c => c.startsWith('GET'))).toHaveLength(2);
    // a read (GET) or a refused write drops nothing
    await backendFetch(URL);
    expect(writes).toHaveLength(1);
  });
});
