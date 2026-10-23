import {readdirSync, readFileSync} from 'node:fs';
import path from 'node:path';
import {describe, expect, it, vi} from 'vitest';
import {createMarketInsightContextService} from '../lib/server/market-insight/context-service.server.js';
import {CONTEXT_CONFIG} from './market-insight-fixtures.js';

const client = path.resolve(__dirname, '..');
function sources(dir) {
  return readdirSync(dir, {withFileTypes: true}).flatMap(entry => {
    if (entry.name.startsWith('.') || ['node_modules', 'tests', 'test-results', 'playwright-report'].includes(entry.name)) return [];
    const file = path.join(dir, entry.name);
    return entry.isDirectory() ? sources(file) : /\.[cm]?[jt]sx?$/.test(entry.name) ? [file] : [];
  });
}

describe('guard: one session_schedule reader, including server code', () => {
  it('only the canonical dashboard loader names the schedule as a file input', () => {
    const readers = sources(client).filter(file => {
      const code = readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '');
      return /(?:path\.join\([^;]*|schedule:\s*)["']session_schedule\.yaml["']/.test(code);
    }).map(file => path.relative(client, file).replaceAll('\\', '/'));
    expect(readers).toEqual(['components/dashboard/server-config.js']);
  });
});

describe('Insight shared schedule contract', () => {
  it('uses the shell loader and preserves the complete public DTO', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-08T10:05:00+05:30'));
    try {
      // T-1561: the era in force on this date since T-1543 (session_schedule.yaml), as the shared fixture names it
      const session = vi.fn(async () => ({schedule: {eras: [{id: 'NSE-CAS-2026-09', valid_from: '2026-09-07', valid_to: null,
        segments: {INDEX: {frozen: ['15:15', '15:35']}, FO: {continuous: ['09:15', '15:40']}}, index_option_expiry_instant: '15:30'}]}}));
      const inputs = {
        'market_context.yaml': 'stale_after_seconds: 180\nlive_sources: [KITE_LIVE]\nwalls:\n  near_wall_pct: 0.3\nbuildup:\n  atm_strikes_each_side: 2',
        'risk.yaml': 'option_quality:\n  max_bid_ask_spread_percent: 2\n  min_option_volume: 100\n  min_option_oi: 500',
        'market_calendar.json': JSON.stringify({holidays: CONTEXT_CONFIG.holidays, year: 2026, verified_on: '2026-10-02'}),
      };
      const read = vi.fn(async file => inputs[path.basename(file)] ?? null);
      const service = createMarketInsightContextService({directory: () => '/fixture', read, session});
      expect(await service.get()).toEqual(CONTEXT_CONFIG);
      expect(session).toHaveBeenCalledTimes(1);
      expect(session).toHaveBeenCalledWith('/fixture');
      expect(read).toHaveBeenCalledTimes(3);
    } finally { vi.useRealTimers(); }
  });
});
