// T-1946 / T-2080 (live 29 Oct 03:20: TEST data on, every lane 0, "CHOOSE A RECORDED SESSION ON BACKTEST · TEST A DAY").
// Root cause: both Test-a-day runs of 26 Oct FAILED "MemoryError" (a 2 GB address-space cap at 988 MB resident), so no
// run existed; and TEST with no run picked showed nothing, even when a finished run existed. Old code: no newest-run
// pick, the lane said "choose a recorded session" with no reason, the raw "MemoryError" was shown. SIMULATED bodies.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';

const R = createRequire(import.meta.url)('../lib/desk-logic/desk-review.js');
const FAILED = {run_id: '2026-10-26_20261028T022401Z', session: '2026-10-26', state: 'FAILED', error: 'MemoryError'};
const DONE = {run_id: '2026-10-22_x', session: '2026-10-22', state: 'DONE', window: {start: '2026-10-22T09:15:00+05:30', end: '2026-10-22T15:30:00+05:30'}};

describe('T-1946 TEST data shows a run, or says why not and how to start one', () => {
  it('the Test a day run list says the failure in words', () => {
    const view = R.testDayView({runs: [FAILED], configured: true}, {available: true, enabled: true, active: true}, false);
    expect(view.rows[0].text).toBe('2026-10-26 · failed · ran out of its memory allowance');
  });
});
