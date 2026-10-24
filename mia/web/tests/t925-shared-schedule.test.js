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
const code = file => readFileSync(file, 'utf8').replace(/\/\*[\s\S]*?\*\/|^\s*\/\/.*$/gm, '');
const rel = file => path.relative(client, file).replaceAll('\\', '/');
const READER = 'lib/server/mia-config.js';

describe('guard: one session_schedule reader, including server code', () => {
  it('only the one web config reader names the schedule as a file input', () => {
    const readers = sources(client).filter(file => /(?:path\.join\([^;]*|schedule:\s*)["']session_schedule\.yaml["']/.test(code(file))).map(rel);
    expect(readers).toEqual([READER]);
  });
});

describe('guard (T-1208): one config reader for the web', () => {
  it('only the config reader (and the service-token file reader) opens files', () => {
    const runtime = ['app', 'components', 'lib', 'hooks'].flatMap(dir => sources(path.join(client, dir)));
    const fsUsers = runtime.filter(file => /from\s+["'](?:node:)?fs(?:\/promises)?["']|require\(\s*["'](?:node:)?fs/.test(code(file))).map(rel);
    expect(fsUsers.sort()).toEqual([READER, 'lib/server/service-token.server.js']);
  });

  it('no second YAML/config reader is defined next to it', () => {
    const copies = sources(client).filter(file => rel(file) !== READER)
      .filter(file => /\bfunction\s+(?:sectionValue|nestedValue|nestedYamlValue|topValue|yamlBlock|configDir|parseCalendar|timerSlots)\b|\b(?:nested\w*|configDir)\s*=\s*nested/.test(code(file)))
      .map(rel);
    expect(copies).toEqual([]);
  });
});

describe('Insight shared schedule contract', () => {
  it('derives the schedule from the same one read and preserves the complete public DTO', async () => {
    vi.useFakeTimers();
    vi.setSystemTime(new Date('2026-10-08T10:05:00+05:30'));
    try {
      // T-1561: the era in force on this date since T-1543 (session_schedule.yaml), as the shared fixture names it
      const schedule = [
        'eras:', '  - id: "NSE-CAS-2026-09"', '    valid_from: "2026-09-07"', '    valid_to: null', '    segments:',
        '      INDEX:', '        frozen: ["15:15", "15:35"]', '      FO:', '        continuous: ["09:15", "15:40"]',
        '    index_option_expiry_instant: "15:30"', '',
      ].join('\n');
      const inputs = {
        'market_context.yaml': 'stale_after_seconds: 180\nlive_sources: [KITE_LIVE]\nwalls:\n  near_wall_pct: 0.3\nbuildup:\n  atm_strikes_each_side: 2',
        'risk.yaml': 'option_quality:\n  max_bid_ask_spread_percent: 2\n  min_option_volume: 100\n  min_option_oi: 500',
        'market_calendar.json': JSON.stringify({holidays: CONTEXT_CONFIG.holidays, year: 2026, verified_on: '2026-10-02'}),
        'session_schedule.yaml': schedule,
        'session_days.json': JSON.stringify({days: {}, special: {}}),   // T-1641: the server reader's day answers
      };
      const read = vi.fn(async file => {
        if (!(path.basename(file) in inputs)) throw new Error('missing');
        return inputs[path.basename(file)];
      });
      const service = createMarketInsightContextService({directory: () => '/fixture', read, env: {}});
      expect(await service.get()).toEqual(CONTEXT_CONFIG);
      // each file once, all under the one config folder (the schedule is not read a second time by a shell loader)
      expect(read.mock.calls.map(([file]) => path.basename(file)).sort()).toEqual(Object.keys(inputs).sort());
      expect(read.mock.calls.every(([file]) => file.startsWith(path.join('/fixture', '')))).toBe(true);
    } finally { vi.useRealTimers(); }
  });
});
