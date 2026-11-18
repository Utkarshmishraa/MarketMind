import { afterEach, describe, expect, it, vi } from 'vitest';
import { brokerHoldingsState } from '../lib/portfolio-broker';
import { getKiteConnection, getKiteHoldingsResult } from '../lib/api-client.js';

afterEach(() => { vi.restoreAllMocks(); vi.unstubAllGlobals(); });

describe('portfolio broker state (FT-14)', () => {
  const fail503 = { ok: false, status: 503, detail: 'No broker account configured. Add one in Settings → Broker Connections.', rows: [] };

  it('connected Kite + failed holdings read says so, with the real reason, not "no broker account"', () => {
    const s = brokerHoldingsState({ connected: true }, fail503);
    expect(s).toMatchObject({ state: 'holdings-unavailable', connected: true, tone: 'warn', title: 'Kite is connected, but holdings could not be read' });
    expect(s.detail).toContain('No broker account configured');
  });
  it('not connected is stated as that', () => {
    expect(brokerHoldingsState({ connected: false }, fail503)).toMatchObject({ state: 'not-connected', connected: false, title: 'Kite is not connected on this machine' });
  });
  it('an unreadable status is "could not be checked", never "not connected"', () => {
    expect(brokerHoldingsState(null, { ok: false, status: 0, detail: 'The MarketMind server did not answer', rows: [] }))
      .toMatchObject({ state: 'unknown', connected: null });
  });
  it('success with rows or none', () => {
    expect(brokerHoldingsState({ connected: true }, { ok: true, status: 200, rows: [{}, {}] })).toMatchObject({ state: 'holdings-ok', title: 'Kite holdings available (2)' });
    expect(brokerHoldingsState({ connected: true }, { ok: true, status: 200, rows: [] }).title).toBe('Kite returned no holdings');
  });
});

describe('holdings fetchers keep the failure reason', () => {
  it('returns the upstream detail instead of an empty list', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: false, status: 503, headers: new Headers(), json: async () => ({ detail: 'Live sync failed: token expired' }) })));
    expect(await getKiteHoldingsResult()).toMatchObject({ ok: false, status: 503, detail: 'Live sync failed: token expired', rows: [] });
  });
  it('never throws when the service is down', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => { throw new TypeError('network'); }));
    expect(await getKiteHoldingsResult()).toMatchObject({ ok: false, status: 0 });
    expect(await getKiteConnection()).toBeNull();
  });
  it('reads the connection flag', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, status: 200, headers: new Headers(), json: async () => ({ connected: true, hasApiKey: true }) })));
    expect(await getKiteConnection()).toEqual({ connected: true });
  });
});
