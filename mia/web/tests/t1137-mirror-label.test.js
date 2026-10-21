// T-1137: on the dev stack's read-only live mirror every market-data answer says it came from production.
import { afterEach, describe, expect, it } from 'vitest';
import { createMarketInsightRelayService } from '../lib/server/market-insight/relay-service.server.js';

const ok = () => Promise.resolve({ ok: true, status: 200, json: () => Promise.resolve({ spot: 25184.3 }) });
const relay = () => createMarketInsightRelayService({ backendUrl: () => 'http://marketmind-prod-market-data:8004', request: ok });

describe('T-1137 mirror label', () => {
  afterEach(() => { delete process.env.MARKETMIND_MARKET_SOURCE; });
  it('labels every answer on the mirror', async () => {
    process.env.MARKETMIND_MARKET_SOURCE = 'mirror';
    const out = await relay().get(['market', 'indices'], '');
    expect(out.status).toBe(200);
    expect(out.body.data_source).toBe('MIRRORED FROM PRODUCTION (read-only)');
    expect(out.headers['X-MarketMind-Source']).toBe('mirror');
  });
  it('leaves production answers unchanged', async () => {
    const out = await relay().get(['market', 'indices'], '');
    expect(out.body.data_source).toBeUndefined();
  });
});
