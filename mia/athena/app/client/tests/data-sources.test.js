import { afterEach, describe, expect, it, vi } from 'vitest';

import {
  DATA_SOURCES_PATH, buildRows, selectDataSource, unavailableReason, validSelection,
} from '../lib/data-sources.js';
import { GET, POST } from '../app/api/data-sources/route.js';

const payload = {
  data_types: {
    indices: 'Index quotes, VIX and breadth',
    option_chain: 'Option chain and derived',
    history: 'Option candles',
    instruments: 'Contract facts',
  },
  providers: [
    { name: 'KITE', label: 'Kite', supports: ['history', 'indices', 'instruments', 'option_chain'], configured: true, healthy: true },
    { name: 'INSIGHT_REMOTE', label: 'Remote', supports: ['history', 'indices', 'option_chain'], configured: false, healthy: false,
      last_error: 'INSIGHT_REMOTE_BASE_URL is not set' },
  ],
  selection: { indices: 'KITE', option_chain: 'KITE', history: 'KITE', instruments: 'KITE' },
  default: { indices: 'KITE', option_chain: 'KITE', history: 'KITE', instruments: 'KITE' },
  history: [],
};

afterEach(() => vi.unstubAllGlobals());

describe('T-192 data-source rows', () => {
  it('builds one row per family with the current provider and the reason an alternative is unavailable', () => {
    const rows = buildRows(payload);
    expect(rows.map(r => r.key)).toEqual(['indices', 'option_chain', 'history', 'instruments']);
    const chain = rows.find(r => r.key === 'option_chain');
    expect(chain.current).toBe('KITE');
    expect(chain.isDefault).toBe(true);
    expect(chain.options.find(o => o.name === 'INSIGHT_REMOTE').disabledReason).toMatch(/not set/);
    const facts = rows.find(r => r.key === 'instruments');
    expect(facts.options.find(o => o.name === 'INSIGHT_REMOTE').disabledReason).toMatch(/does not provide/);
    expect(facts.options.find(o => o.name === 'KITE').disabledReason).toBe('');
  });

  it('flags an unhealthy current provider and keeps unknown data types visible', () => {
    const rows = buildRows({
      ...payload,
      data_types: { ...payload.data_types, futures: 'Futures quotes' },
      providers: [{ ...payload.providers[0], healthy: false, last_error: 'Kite session expired' }, payload.providers[1]],
    });
    expect(rows.find(r => r.key === 'indices').currentHealth).toBe('Kite session expired');
    expect(rows.at(-1).key).toBe('futures');
  });

  it('returns no rows for an empty payload and checks providers defensively', () => {
    expect(buildRows(null)).toEqual([]);
    expect(unavailableReason(null, 'indices')).toMatch(/not reported/);
  });
});

describe('T-192 selection request', () => {
  it('posts only {data_type, provider} to the same-origin route', async () => {
    const fetcher = vi.fn().mockResolvedValue({ ok: true, json: async () => ({ selected: 'KITE', warning: null }) });
    await selectDataSource('option_chain', 'KITE', fetcher);
    const [url, init] = fetcher.mock.calls[0];
    expect(url).toBe(DATA_SOURCES_PATH);
    expect(url.startsWith('/api/')).toBe(true);
    expect(init.method).toBe('POST');
    expect(JSON.parse(init.body)).toEqual({ data_type: 'option_chain', provider: 'KITE' });
  });

  it('rejects malformed selections before sending', async () => {
    const fetcher = vi.fn();
    expect(validSelection('option_chain', 'kite')).toBe(false);
    await expect(selectDataSource('../x', 'KITE', fetcher)).rejects.toThrow(/Invalid/);
    expect(fetcher).not.toHaveBeenCalled();
  });
});

describe('T-192 /api/data-sources route', () => {
  it('relays GET to the Insight data service /api/sources only', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => payload });
    vi.stubGlobal('fetch', fetchMock);
    const response = await GET();
    expect(response.status).toBe(200);
    expect((await response.json()).selection.indices).toBe('KITE');
    expect(fetchMock.mock.calls[0][0]).toMatch(/^http:\/\/127\.0\.0\.1:8004\/api\/sources$/);
  });

  it('validates POST bodies and forwards only the two fields', async () => {
    const fetchMock = vi.fn().mockResolvedValue({ ok: true, status: 200, json: async () => ({ selected: 'INSIGHT_REMOTE' }) });
    vi.stubGlobal('fetch', fetchMock);
    const bad = await POST(new Request('http://localhost/api/data-sources', { method: 'POST', body: JSON.stringify({ data_type: 1 }) }));
    expect(bad.status).toBe(400);
    expect(fetchMock).not.toHaveBeenCalled();
    const ok = await POST(new Request('http://localhost/api/data-sources', {
      method: 'POST', body: JSON.stringify({ data_type: 'indices', provider: 'INSIGHT_REMOTE', extra: 'drop-me' }),
    }));
    expect(ok.status).toBe(200);
    expect(JSON.parse(fetchMock.mock.calls[0][1].body)).toEqual({ data_type: 'indices', provider: 'INSIGHT_REMOTE' });
  });

  it('passes the service error through and reports an unreachable service as 502', async () => {
    vi.stubGlobal('fetch', vi.fn().mockResolvedValue({
      ok: false, status: 409, json: async () => ({ detail: 'INSIGHT_REMOTE is not configured', status: 'UNCONFIGURED', provider: 'INSIGHT_REMOTE' }),
    }));
    const refused = await POST(new Request('http://localhost/api/data-sources', {
      method: 'POST', body: JSON.stringify({ data_type: 'indices', provider: 'INSIGHT_REMOTE' }),
    }));
    expect(refused.status).toBe(409);
    expect((await refused.json()).detail).toMatch(/not configured/);
    vi.stubGlobal('fetch', vi.fn().mockRejectedValue(new Error('ECONNREFUSED')));
    expect((await GET()).status).toBe(502);
  });
});
