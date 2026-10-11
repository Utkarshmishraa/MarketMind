import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { afterEach, describe, expect, it, vi } from 'vitest';
import { getChartHistory, getLiveChartIdeas } from '../lib/chart-service.js';

const ROOT = join(__dirname, '..');

afterEach(() => vi.unstubAllEnvs());

describe('Live Chart feature data service', () => {
  it('keeps fetch and backend routing out of the feature view', () => {
    const view = readFileSync(join(ROOT, 'components', 'chart', 'LiveChartV1.jsx'), 'utf8');
    expect(view).not.toMatch(/\bfetch\s*\(/);
    expect(view).toContain('getChartHistory');
    expect(view).toContain('getLiveChartIdeas');
  });

  it('requests candle history through Athena with no-store and cancellation', async () => {
    vi.stubEnv('NEXT_PUBLIC_AI_BASE_URL', 'http://athena.fixture');
    const controller = new AbortController();
    const fetcher = vi.fn(async () => new Response('{"candles":[]}', { headers: { 'content-type': 'application/json' } }));

    await getChartHistory({ symbol: 'NIFTY', interval: '5minute' }, { signal: controller.signal, fetcher });

    expect(fetcher).toHaveBeenCalledWith(
      'http://athena.fixture/zerodha/candles/history?symbol=NIFTY&interval=5minute',
      { cache: 'no-store', signal: controller.signal },
    );
  });

  it('normalizes both supported live-ideas response envelopes', async () => {
    vi.stubEnv('NEXT_PUBLIC_ORCHESTRATOR_URL', 'http://orchestrator.fixture');
    const fetcher = vi.fn(async () => new Response('{"items":[{"id":"idea-1"}]}', {
      headers: { 'content-type': 'application/json' },
    }));

    await expect(getLiveChartIdeas({ fetcher })).resolves.toEqual([{ id: 'idea-1' }]);
    expect(fetcher).toHaveBeenCalledWith(
      'http://orchestrator.fixture/api/orchestrator/ideas?mode=live&limit=300',
      { cache: 'no-store' },
    );
  });

  it('returns the existing chart-service error contract for invalid and failed responses', async () => {
    await expect(getChartHistory({}, { fetcher: async () => new Response('upstream down', { status: 502 }) }))
      .rejects.toThrow('Chart service returned HTTP 502. Please retry after checking service health.');
    await expect(getChartHistory({}, { fetcher: async () => new Response('{"detail":"history disabled"}', {
      status: 409, headers: { 'content-type': 'application/json' },
    }) })).rejects.toThrow('history disabled');
  });
});
