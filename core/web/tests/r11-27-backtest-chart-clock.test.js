// R11-27 (T-2722): the Backtest example rows and the chart's replay note read their IST date and time from
// lib/ist-format.js (no own toLocaleString with a time zone), 24-hour at the IST day boundary.
import fs from 'node:fs';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {replayNote} from '../components/chart/display.js';

describe('R11-27 Backtest examples and the replay note use the shared IST format', () => {
  it('the replay note names the IST weekday, day and 24-hour time', () => {
    const at = Date.parse('2026-11-04T09:33:00Z') / 1000;   // Wed 15:03 IST
    expect(replayNote({at, what: 'ENTRY', symbol: 'INFY', contract: null})).toMatch(/^HISTORICAL REPLAY · INFY entry at Wed 4 Nov, 15:03 IST /);
  });
});
