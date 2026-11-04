// R11-27 (T-2722): the Backtest example rows and the chart's replay note read their IST date and time from
// lib/ist-format.js (no own toLocaleString with a time zone), 24-hour at the IST day boundary.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {exampleRows} from '../components/backtesting/model.js';
import {replayNote} from '../components/chart/display.js';

const files = ['../components/backtesting/model.js', '../components/chart/display.js'];

describe('R11-27 Backtest examples and the replay note use the shared IST format', () => {
  for (const file of files) {
    it(`${file} has no own IST formatter`, () => {
      const src = fs.readFileSync(fileURLToPath(new URL(file, import.meta.url)), 'utf8');
      expect(src).not.toMatch(/toLocale(?:Date|Time)?String\([^)]*timeZone|hour12\s*:/);
    });
  }
  it('an example entry just after IST midnight reads "5 Oct 2026, 00:05"; a missing time reads "unknown"', () => {
    const rows = exampleRows({wins: [{rank: 0, symbol: 'TCS', entry_at: '2026-10-04T18:35:00Z', entry: 1, stop: 0.5, t1: 2, outcome: 'T1_BEFORE_STOP', net_rupees: 10}],
      losses: [{rank: 1, symbol: 'INFY', entry_at: null, outcome: 'STOP_FIRST', net_rupees: -5}]});
    expect(Object.fromEntries(rows.map(r => [r.symbol, r.entry]))).toEqual({TCS: '5 Oct 2026, 00:05', INFY: 'unknown'});
  });
  it('the replay note names the IST weekday, day and 24-hour time', () => {
    const at = Date.parse('2026-11-04T09:33:00Z') / 1000;   // Wed 15:03 IST
    expect(replayNote({at, what: 'ENTRY', symbol: 'INFY', contract: null})).toMatch(/^HISTORICAL REPLAY · INFY entry at Wed 4 Nov, 15:03 IST /);
  });
});
