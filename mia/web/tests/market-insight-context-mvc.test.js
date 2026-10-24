import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { describe, expect, it, vi } from 'vitest';
import { createMarketInsightContextController } from '../lib/server/market-insight/context-controller.js';
import { createMarketInsightContextService } from '../lib/server/market-insight/context-service.server.js';

const routeSource = readFileSync(join(__dirname, '..', 'app', 'api', 'market-insight', 'context', 'route.js'), 'utf8');

describe('Market Insight context MVC boundary', () => {
  it('keeps the route as a thin GET adapter', () => {
    expect(routeSource.trim().split(/\r?\n/).length).toBeLessThanOrEqual(5);
    expect(routeSource).toContain('marketInsightContextController.get()');
    expect(routeSource).not.toMatch(/readFile|buildContextConfig|NextResponse\.json/);
  });

  it('reads only configured files, names missing inputs, and returns the explicit context DTO', async () => {
    const values = new Map([
      ['market_context.yaml', 'stale_after_seconds: 90\nlive_sources: [KITE]'],
      ['risk.yaml', 'option_quality:\n  max_bid_ask_spread_percent: 5\n  min_option_volume: 10\n  min_option_oi: 20'],
      ['market_calendar.json', '{"year":2026,"verified_on":"2026-10-01","holidays":[]}'],
    ]);
    const reads = [];
    const service = createMarketInsightContextService({
      directory: () => '/safe/config',
      read: vi.fn(async (file) => {
        reads.push(file);
        const name = file.split(/[\\/]/).pop();
        if (!values.has(name)) throw new Error('missing');
        return values.get(name);
      }),
    });
    const body = await service.get();

    expect(reads).toHaveLength(5);   // T-1208: market_context, risk, calendar, the schedule and its day answers (T-1641), each once
    expect(reads.every(file => file.startsWith(join('/safe/config', '')))).toBe(true);
    expect(body).toMatchObject({
      stale_after_seconds: 90,
      live_sources: ['KITE'],
      option_quality: { max_bid_ask_spread_percent: 5, min_option_volume: 10, min_option_oi: 20 },
      holidays: [],
      holidays_year: 2026,
      schedule: { source: 'mia/config/session_schedule.yaml', index_frozen: null },
    });
    expect(body.problems).toContain('index frozen window not readable in session_schedule.yaml');
  });

  it('returns the same read-only no-store HTTP response contract', async () => {
    const controller = createMarketInsightContextController({ get: async () => ({ stale_after_seconds: null, problems: ['missing'] }) });
    const response = await controller.get();
    expect(response.status).toBe(200);
    expect(response.headers.get('cache-control')).toBe('no-store');
    expect(await response.json()).toEqual({ stale_after_seconds: null, problems: ['missing'] });
  });
});
