// Gate aaab946c (t586 "a hidden tab makes no request"): the request telemetry sent its batch the moment the tab was
// hidden (a POST /api/operations/events from every tab the trader switched away from). A hidden tab now sends nothing;
// the kept rows go out with the next visible flush, or with the page when it is closed (pagehide, keepalive).
// Fails on the old code (it posted on visibilitychange -> hidden). Fake window and fetch; SIMULATED rows only.
import {afterEach, describe, expect, it, vi} from 'vitest';

afterEach(() => { vi.unstubAllGlobals(); vi.useRealTimers(); vi.resetModules(); });

async function load() {
  vi.resetModules();   // a fresh module instance that starts its timers on this fake window
  vi.useFakeTimers();
  const win = new EventTarget();
  win.location = {origin: 'http://127.0.0.1:4000', hostname: '127.0.0.1', protocol: 'http:', pathname: '/dashboard'};
  win.setInterval = setInterval; win.clearInterval = clearInterval;
  const doc = new EventTarget();
  let hidden = false;
  Object.defineProperty(doc, 'hidden', {get: () => hidden});
  const fetch = vi.fn(async () => new Response(null, {status: 204}));
  vi.stubGlobal('window', win); vi.stubGlobal('document', doc); vi.stubGlobal('fetch', fetch);
  const t = await import('../lib/telemetry.js');
  return {t, win, doc, fetch, hide: h => { hidden = h; doc.dispatchEvent(new Event('visibilitychange')); }};
}

describe('request telemetry in a hidden tab', () => {
  it('sends nothing while the tab is hidden, then flushes once it is visible again', async () => {
    const {t, fetch, hide} = await load();
    t.recordRequest({path: '/api/orchestrator/ideas', method: 'POST', status: 200, duration_ms: 12, request_id: 'sim-1'});
    hide(true);
    await vi.advanceTimersByTimeAsync(t.FLUSH_MS * 4);
    expect(fetch).not.toHaveBeenCalled();
    hide(false);
    await vi.advanceTimersByTimeAsync(t.FLUSH_MS);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(JSON.parse(fetch.mock.calls[0][1].body)[0].data.path).toBe('/api/orchestrator/ideas');
  });

  it('sends the kept rows with the page when it is closed (pagehide, keepalive)', async () => {
    const {t, win, fetch, hide} = await load();
    t.recordRequest({path: '/api/tracker/personal/positions', method: 'GET', status: 503, duration_ms: 8, request_id: 'sim-2'});
    hide(true);
    win.dispatchEvent(new Event('pagehide'));
    await vi.advanceTimersByTimeAsync(0);
    expect(fetch).toHaveBeenCalledTimes(1);
    expect(fetch.mock.calls[0][1].keepalive).toBe(true);
  });
});
