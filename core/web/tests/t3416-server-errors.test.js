// T-3416 (from T-3414): the web server's own errors reach the central log store. Before, only the browser's reports
// arrived; a throw on the Next.js server stayed in `docker logs web`. instrumentation.js onRequestError posts one row per
// error (service WEB_SERVER) to the ideas events intake with the service token; bounded; never throws; no query string.
// Fake fetch and token; no network. Fails on the old code (no instrumentation, no module).
import {afterEach, describe, expect, it, vi} from 'vitest';
import {EVENT, MAX_PER_MINUTE, SERVICE, errorRow, reportServerError, resetBudget} from '../lib/server/server-errors.server.js';

afterEach(() => { resetBudget(); vi.unstubAllEnvs(); });
const NOW = new Date('2026-11-13T01:00:00Z');
const ENV = {ORCHESTRATOR_INTERNAL_URL: 'http://ideas:8001'};
const boom = () => Object.assign(new Error('cannot read rows of undefined'), {digest: '12345'});

describe('T-3416 web server errors to the central log store', () => {
  it('one row: the service, the error, the path without its query, method and route', () => {
    const row = errorRow(boom(), {path: '/personal-trades?account=second&token=x', method: 'GET'},
      {routePath: '/personal-trades', routeType: 'render', routerKind: 'App Router'}, NOW, 'id-1');
    expect(row).toMatchObject({event_id: 'id-1', timestamp: '2026-11-13T01:00:00.000Z', service: SERVICE, event: EVENT,
      data: {level: 'ERROR', logger: 'next.server', error_type: 'Error', message: 'cannot read rows of undefined',
        fields: {path: '/personal-trades', method: 'GET', route: '/personal-trades', route_type: 'render', digest: '12345'}}});
    expect(row.data.traceback).toContain('cannot read rows of undefined');
    expect(JSON.stringify(row)).not.toContain('token=x');
    expect(SERVICE).toBe('WEB_SERVER');
  });
  it('posts it to the events intake with the service token and never throws', async () => {
    const calls = [];
    const fetchImpl = vi.fn(async (url, init) => { calls.push([url, init]); return {ok: true}; });
    const ok = await reportServerError(boom(), {path: '/x', method: 'POST'}, {}, {env: ENV, fetchImpl, now: NOW,
      tokenHeaders: () => ({'X-MarketMind-Service-Token': 'tok'})});
    expect(ok).toBe(true);
    expect(calls[0][0]).toBe('http://ideas:8001/api/ideas/operations/events');
    expect(calls[0][1]).toMatchObject({method: 'POST', headers: {'Content-Type': 'application/json', 'X-MarketMind-Service-Token': 'tok'}});
    expect(JSON.parse(calls[0][1].body).service).toBe('WEB_SERVER');
    const down = await reportServerError(boom(), {}, {}, {env: ENV, now: NOW, tokenHeaders: () => ({}),
      fetchImpl: async () => { throw new Error('ECONNREFUSED'); }});
    expect(down).toBe(false);
    expect(await reportServerError(boom(), {}, {}, {env: {}, fetchImpl, now: NOW})).toBe(false);   // no store address
  });
  it('a storm of one failure is bounded per minute', async () => {
    const fetchImpl = vi.fn(async () => ({ok: true}));
    const opts = {env: ENV, fetchImpl, now: NOW, tokenHeaders: () => ({})};
    for (let i = 0; i < MAX_PER_MINUTE + 10; i += 1) await reportServerError(boom(), {}, {}, opts);
    expect(fetchImpl).toHaveBeenCalledTimes(MAX_PER_MINUTE);
    await reportServerError(boom(), {}, {}, {...opts, now: new Date(NOW.getTime() + 60000)});
    expect(fetchImpl).toHaveBeenCalledTimes(MAX_PER_MINUTE + 1);
  });
  it('instrumentation hands every Node server error to it and skips the edge runtime', async () => {
    const seen = [];
    vi.doMock('../lib/server/server-errors.server.js', () => ({reportServerError: (...a) => { seen.push(a); return Promise.resolve(true); }}));
    const {onRequestError} = await import('../instrumentation.js');
    vi.stubEnv('NEXT_RUNTIME', 'edge');
    await onRequestError(boom(), {path: '/a'}, {});
    expect(seen).toHaveLength(0);
    vi.stubEnv('NEXT_RUNTIME', 'nodejs');
    await onRequestError(boom(), {path: '/a'}, {routePath: '/a'});
    expect(seen).toHaveLength(1);
    vi.doUnmock('../lib/server/server-errors.server.js');
  });
});
