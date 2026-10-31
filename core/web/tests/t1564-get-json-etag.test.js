import {afterEach, describe, expect, it, vi} from 'vitest';
import {createReadTransport} from '../lib/backend-transport';
import {getJson} from '../lib/get-json';

// T-1564: the web app's one getJson (lib/get-json.js, through desk-poll.js createReader: the same conditional GET as the
// Desk) sends the last ETag and reuses the last body on a 304, so polls of the list reads no longer re-download unchanged
// 0.3-1 MB bodies. Old code: no If-None-Match was ever sent (cache 'no-store' only) and a 304 would have been an error.
// In the browser the same reader runs in the leader tab of the data hub; here (no window) getJson reads directly.
// SIMULATED payloads only.
const answer = (status, body, etag) => new Response(status === 304 ? null : JSON.stringify(body),
  {status, headers: etag ? {ETag: etag, 'content-type': 'application/json'} : {'content-type': 'application/json'}});
afterEach(() => vi.unstubAllGlobals());

describe('T-1564 conditional getJson', () => {
  it('sends the kept ETag and returns the same body on a 304', async () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    const url = '/api/orchestrator/inbox?mode=live&limit=200&case=304';
    const body = {as_of: '2026-10-23T11:00:00+05:30', items: [{event_id: 'SIM1'}]};
    fetch.mockResolvedValueOnce(answer(200, body, '"inbox-abc"'));
    const first = await getJson(url);
    expect(fetch.mock.calls.at(-1)[1].headers).toEqual({Accept: 'application/json'});
    expect(fetch.mock.calls.at(-1)[1].cache).toBe('no-store');
    fetch.mockResolvedValueOnce(answer(304, null, '"inbox-abc"'));
    const second = await getJson(url);
    expect(fetch.mock.calls.at(-1)[1].headers).toEqual({Accept: 'application/json', 'If-None-Match': '"inbox-abc"'});
    expect(second).toBe(first);   // the same object: React Query keeps the data and its timestamps as they were
  });

  it('takes a changed body and its new ETag after a write', async () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    const url = '/api/orchestrator/ideas?limit=400&case=write';
    fetch.mockResolvedValueOnce(answer(200, {v: 1}, '"ideas-1"'));
    await getJson(url);
    fetch.mockResolvedValueOnce(answer(200, {v: 2}, '"ideas-2"'));
    expect(await getJson(url)).toEqual({v: 2});
    fetch.mockResolvedValueOnce(answer(304, null, '"ideas-2"'));
    expect(await getJson(url)).toEqual({v: 2});
    expect(fetch.mock.calls.at(-1)[1].headers['If-None-Match']).toBe('"ideas-2"');
  });

  it('keeps no validator for a body without an ETag and fails with the server detail on errors', async () => {
    const fetch = vi.fn();
    vi.stubGlobal('fetch', fetch);
    const url = '/api/orchestrator/risk-day?case=plain';
    fetch.mockResolvedValueOnce(answer(200, {ok: 1}, null));
    await getJson(url);
    fetch.mockResolvedValueOnce(answer(503, {detail: 'SIMULATED down'}, null));
    await expect(getJson(url)).rejects.toThrow('SIMULATED down');
    expect(fetch.mock.calls.at(-1)[1].headers).toEqual({Accept: 'application/json'});
    fetch.mockResolvedValueOnce(answer(502, {}, null));
    await expect(getJson(url)).rejects.toThrow('HTTP 502');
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
