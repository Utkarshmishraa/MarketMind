// T-1946 / T-2080 (live 29 Oct 03:20: TEST data on, every lane 0, "CHOOSE A RECORDED SESSION ON BACKTEST · TEST A DAY").
// Root cause: both Test-a-day runs of 26 Oct FAILED "MemoryError" (a 2 GB address-space cap at 988 MB resident), so no
// run existed; and TEST with no run picked showed nothing, even when a finished run existed. Old code: no newest-run
// pick, the lane said "choose a recorded session" with no reason, the raw "MemoryError" was shown. SIMULATED bodies.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {testDayCardView} from '../components/backtesting/model.js';

const R = createRequire(import.meta.url)('../lib/desk-logic/desk-review.js');
const FAILED = {run_id: '2026-10-26_20261028T022401Z', session: '2026-10-26', state: 'FAILED', error: 'MemoryError'};
const DONE = {run_id: '2026-10-22_x', session: '2026-10-22', state: 'DONE', window: {start: '2026-10-22T09:15:00+05:30', end: '2026-10-22T15:30:00+05:30'}};

describe('T-1946 TEST data shows a run, or says why not and how to start one', () => {
  it('opens the newest finished run (failed ones skipped)', () => {
    expect(R.testDayLatest({runs: [FAILED, DONE]})).toEqual({id: DONE.run_id, session: '2026-10-22', window: DONE.window});
    expect(R.testDayLatest({runs: [FAILED]})).toBeNull();
    expect(R.testDayLatest(null)).toBeNull();
  });
  it('no finished run: the last failure in words and how to start one', () => {
    const text = R.testDayNoRun({runs: [FAILED], freeze: {held: false, start: '08:15', end: '15:45'}});   // the server's window
    expect(text).toBe('No finished Test-a-day run yet. The last run (Mon 26 Oct) stopped: ran out of its memory allowance. '
      + 'To start one: Backtest › Test a day, pick a recorded day and press Run this day (outside 08:15–15:45 IST on trading days).');
    expect(R.testDayNoRun({runs: [FAILED]})).toMatch(/press Run this day\.$/);
    expect(R.testDayNoRun({runs: []})).toMatch(/^No finished Test-a-day run yet\. To start one:/);
    expect(text).not.toMatch(/MemoryError/);
  });
  it('the Backtest run lists say the failure in words', () => {
    expect(testDayCardView({runs: [FAILED]}).line).toBe('2026-10-26 · failed · ran out of its memory allowance');
    const view = R.testDayView({runs: [FAILED], configured: true}, {available: true, enabled: true, active: true}, false);
    expect(view.rows[0].text).toBe('2026-10-26 · failed · ran out of its memory allowance');
  });
});
