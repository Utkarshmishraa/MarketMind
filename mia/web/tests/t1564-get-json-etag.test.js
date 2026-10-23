import {describe, expect, it, vi} from 'vitest';
import {createReadTransport} from '../lib/backend-transport';

// T-1564: the web app's getJson (hooks/query-core.ts) sends the last ETag and reuses the last body on a 304, so the
// React Query polls of the list reads no longer re-download unchanged 0.3-1 MB bodies. Old code: no If-None-Match was
// ever sent (cache 'no-store' only) and a 304 would have been an error. SIMULATED payloads only.
vi.mock('@/lib/api-client', () => ({backendFetch: vi.fn()}));
const {backendFetch} = await import('@/lib/api-client');
const {getJson} = await import('../hooks/query-core');

const answer = (status, body, etag) => ({status, ok: status >= 200 && status < 300, headers: new Headers(etag ? {ETag: etag} : {}),
  json: async () => { if (status === 304) throw new Error('no body'); return body; }});

describe('T-1564 conditional getJson', () => {
  it('sends the kept ETag and returns the same body on a 304', async () => {
    const url = '/api/orchestrator/inbox?mode=live&limit=200&case=304';
    const body = {as_of: '2026-10-23T11:00:00+05:30', items: [{event_id: 'SIM1'}]};
    backendFetch.mockResolvedValueOnce(answer(200, body, '"inbox-abc"'));
    const first = await getJson(url);
    expect(backendFetch.mock.calls.at(-1)[1]).toEqual({cache: 'no-store'});
    backendFetch.mockResolvedValueOnce(answer(304, null, '"inbox-abc"'));
    const second = await getJson(url);
    expect(backendFetch.mock.calls.at(-1)[1]).toEqual({cache: 'no-store', headers: {'If-None-Match': '"inbox-abc"'}});
    expect(second).toBe(first);   // the same object: React Query keeps the data and its timestamps as they were
  });

  it('takes a changed body and its new ETag after a write', async () => {
    const url = '/api/orchestrator/ideas?limit=400&case=write';
    backendFetch.mockResolvedValueOnce(answer(200, {v: 1}, '"ideas-1"'));
    await getJson(url);
    backendFetch.mockResolvedValueOnce(answer(200, {v: 2}, '"ideas-2"'));
    expect(await getJson(url)).toEqual({v: 2});
    backendFetch.mockResolvedValueOnce(answer(304, null, '"ideas-2"'));
    expect(await getJson(url)).toEqual({v: 2});
    expect(backendFetch.mock.calls.at(-1)[1].headers).toEqual({'If-None-Match': '"ideas-2"'});
  });

  it('keeps no validator for a body without an ETag and still fails on errors', async () => {
    const url = '/api/orchestrator/risk-day?case=plain';
    backendFetch.mockResolvedValueOnce(answer(200, {ok: 1}, null));
    await getJson(url);
    backendFetch.mockResolvedValueOnce(answer(503, {detail: 'SIMULATED down'}, null));
    await expect(getJson(url)).rejects.toThrow('SIMULATED down');
    expect(backendFetch.mock.calls.at(-1)[1]).toEqual({cache: 'no-store'});
  });

  it('the read transport never hands a 304 to a caller that sent no validator', async () => {
    let release;
    const fetcher = vi.fn((url, init) => (init.headers?.get?.('if-none-match')
      ? new Promise(r => { release = () => r(new Response(null, {status: 304})); })
      : Promise.resolve(new Response('{"items":[1]}', {headers: {'content-type': 'application/json'}}))));
    const read = createReadTransport(fetcher);
    const conditional = read('/inbox', {headers: new Headers({'If-None-Match': '"inbox-abc"'})});
    const plain = await read('/inbox', {headers: new Headers()});
    expect(plain.status).toBe(200);
    release();
    expect((await conditional).status).toBe(304);
    expect(fetcher).toHaveBeenCalledTimes(2);
  });
});
