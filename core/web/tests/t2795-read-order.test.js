// T-2795: the Desk opened ~17 reads in one burst over HTTP/1.1 (6 connections per origin, one held by the event stream),
// so the cheap header reads queued in the browser behind the heavy lists. The browser's GETs now go out in one read
// order (lib/read-order.js): header facts first and always with a free connection, nothing dropped (T-3266: the 'later'
// lane went with the old Desk's low-priority panels). Behaviour on mocked fetches.
import {afterEach, describe, expect, it, vi} from 'vitest';
import {backendFetch, resetReadOrder} from '../lib/api-client.js';
import {FIRST_PATHS, MAX_IN_FLIGHT, createReadScheduler, laneOf} from '../lib/read-order.js';
import deskSources from '../lib/desk-logic/desk-sources.js';
import {SWITCHES_PATH} from '../lib/session-controls.js';
import {CONFIG_CONTEXT_PATH} from '../lib/config-context.js';
import {SHELL_HEALTH_PATH} from '../lib/shell-health.js';
import {TEST_MODE_PATH} from '../lib/test-mode.js';
import {DATASETS, QUERY_KEYS, SHELL_MACHINE_PATH} from '../hooks/query-core';

afterEach(() => { vi.unstubAllGlobals(); resetReadOrder(); });

const settle = () => new Promise(r => setTimeout(r, 0));

/** A fetch whose every answer the test releases by hand; `started` lists the paths in the order they reached it. */
function heldFetch() {
  const started = [], pending = new Map();
  const fetch = vi.fn(input => new Promise(resolve => {
    const url = String(input);
    started.push(url);
    pending.set(url, () => resolve({ok: true, status: 200, headers: new Headers({'content-type': 'application/json'}),
      clone() { return this; }, json: async () => ({url})}));
  }));
  const answer = async url => { pending.get(url)(); pending.delete(url); await settle(); await settle(); };
  return {fetch, started, answer};
}

const HEAVY = ['/api/ideas/list?mode=live&limit=400', '/api/ideas/observed-signals', '/api/ideas/inbox?mode=live&view=history',
  '/api/ideas/monitor?mode=live&view=desk', '/api/ideas/picks', '/api/ideas/risk-budget'];
const HEADER = ['/api/ideas/ui-prefs/switches', '/api/ideas/session/mode', '/api/ideas/config-context', '/api/shell/machine',
  '/api/broker/session/today'];

describe('T-2795 the browser read order', () => {
  it('a header read issued behind a burst of heavy reads starts at once; header reads go before waiting heavy ones; none is dropped', async () => {
    const net = heldFetch();
    vi.stubGlobal('window', {});
    vi.stubGlobal('fetch', net.fetch);
    const reads = [...HEAVY, ...HEADER].map(url => backendFetch(url));   // the page's burst, heavy lists first
    await settle();
    // old code: all 12 went out at once and queued in the browser; now one connection is always left for the header
    expect(net.started).toEqual([...HEAVY.slice(0, MAX_IN_FLIGHT - 1), HEADER[0]]);
    for (const url of HEADER.slice(0, -1)) await net.answer(url);              // each header answer frees its slot ...
    expect(net.started.slice(MAX_IN_FLIGHT)).toEqual(HEADER.slice(1));         // ... for the next header, not a heavy read
    await net.answer(HEADER.at(-1));
    expect(net.started).not.toContain(HEAVY[4]);                                // the heavy lane keeps its own limit
    await net.answer(HEAVY[0]);
    await net.answer(HEAVY[1]);
    expect(net.started.slice(-2)).toEqual([HEAVY[4], HEAVY[5]]);
    for (const url of HEAVY.slice(2)) await net.answer(url);
    const bodies = await Promise.all(reads.map(p => p.then(r => r.json())));
    expect(bodies.map(b => b.url)).toEqual([...HEAVY, ...HEADER]);       // every read answered its own caller
    expect(net.fetch).toHaveBeenCalledTimes(11);
  });

  it('writes, streams and the server side are never queued', async () => {
    const net = heldFetch();
    vi.stubGlobal('window', {});
    vi.stubGlobal('fetch', net.fetch);
    HEAVY.forEach(url => backendFetch(url));
    backendFetch('/api/ideas/alerts/acks', {method: 'POST', body: '{}'});
    backendFetch('/api/broker/zerodha/prices/stream?symbols=INFY');
    await settle();
    expect(net.started).toContain('/api/ideas/alerts/acks');
    expect(net.started).toContain('/api/broker/zerodha/prices/stream?symbols=INFY');
  });

  it('a queued read its caller cancels leaves the queue (AbortError) and never reaches the network', async () => {
    const s = createReadScheduler();
    const never = () => new Promise(() => {});
    for (let i = 0; i < 4; i += 1) s.run('normal', never);                     // heavy reads that do not answer
    const queued = new AbortController(), start = vi.fn(never);
    const cancelled = s.run('normal', start, queued.signal);
    expect(s.stats().queued.normal).toBe(1);
    queued.abort();
    await expect(cancelled).rejects.toMatchObject({name: 'AbortError'});
    expect(start).not.toHaveBeenCalled();
    expect(s.stats().queued.normal).toBe(0);
  });

  it('the lanes name the readers\' own paths', () => {
    vi.stubGlobal('window', {location: {origin: 'http://127.0.0.1:4000'}});
    const browserPath = name => {
      const d = DATASETS[name];
      return d.base === 'server' ? `/api/broker${d.path}` : d.path;
    };
    expect([...FIRST_PATHS].sort()).toEqual([SWITCHES_PATH, browserPath('sessionMode'), CONFIG_CONTEXT_PATH, SHELL_MACHINE_PATH,
      browserPath('sessionToday'), SHELL_HEALTH_PATH, QUERY_KEYS.marketIndices[1], TEST_MODE_PATH].sort());
    // T-3266: the old Desk's low-priority panels went with it, and so did their 'later' lane: an unknown lane is normal
    expect(createReadScheduler().stats().queued).toEqual({first: 0, normal: 0});
    expect(laneOf('http://127.0.0.1:4000/api/ideas/alerts/history?date=2026-11-05')).toBe('normal');
    expect(laneOf('/api/ideas/session/mode')).toBe('first');
    expect(laneOf(`/api/ideas${deskSources.SOURCES.ideas.url.slice('/api/ideas'.length)}`)).toBe('normal');
  });
});
