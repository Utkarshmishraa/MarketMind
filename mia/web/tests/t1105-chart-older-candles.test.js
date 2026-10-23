import {afterEach, describe, expect, it, vi} from 'vitest';
import {getJson} from '../lib/get-json';

// T-1105 (live 19 Oct 09:38): scroll-back passed a time limit (number) where fetch needs an AbortSignal, so every
// "load older candles" threw "Failed to convert value to 'AbortSignal'". The chart now reads through the one getJson
// (lib/get-json.js; its own copy is gone), which takes a time limit or the caller's AbortSignal.
const ok = () => new Response('{"candles":[]}', {headers: {'content-type': 'application/json'}});
afterEach(() => vi.unstubAllGlobals());

describe('chart reads: a time limit or an AbortSignal', () => {
  it('turns a time limit into an AbortSignal fetch accepts', async () => {
    const fetch = vi.fn(async (_url, init) => { expect(init.signal).toBeInstanceOf(AbortSignal); expect(init.signal.aborted).toBe(false); return ok(); });
    vi.stubGlobal('fetch', fetch);
    await expect(getJson('/mia-backend/server/zerodha/candles/history?symbol=X', 25_000)).resolves.toEqual({candles: []});
    expect(fetch).toHaveBeenCalledTimes(1);
  });
  it("the caller's AbortSignal cancels the read ('aborted', never a time-out)", async () => {
    vi.stubGlobal('fetch', vi.fn(() => new Promise(() => {})));
    const controller = new AbortController();
    const pending = getJson('/mia-backend/server/zerodha/candles/history?symbol=Y', controller.signal, 25_000);
    controller.abort();
    await expect(pending).rejects.toThrow('aborted');
  });
});
