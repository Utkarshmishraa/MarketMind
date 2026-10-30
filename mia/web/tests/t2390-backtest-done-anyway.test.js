import {describe, expect, it} from 'vitest';
import {jobsCard} from '../components/system/system-screens.js';

// T-2390 (owner 30 Oct 08:30: "why am I seeing it today, should it not be updated?"): backtest_run failed at 18:31
// because a deploy's rebuild held the lock; that rebuild made the results current. Fixture shaped like batch-health.
const failed = (job, finished) => ({job, session: '2026-10-29', status: 'FAILED', exit_code: 1, finished_at: finished,
  reason: 'exit code 1: backtest run not started: another backtest run holds the lock'});
const batch = (results) => ({jobs: [
  {job: 'backtest_fetch', session: '2026-10-29', status: 'SUCCESS', finished_at: '2026-10-29T13:01:35Z'},
  failed('backtest_run', '2026-10-29T13:01:40Z'), failed('backtest_stale_rebuild', '2026-10-29T13:01:42Z'),
  failed('alert_candidates', '2026-10-29T13:01:44Z')], backtest_results: results});
const current = {expected_session: '2026-10-29', covered_through: '2026-10-29', run_finished_at: '2026-10-29T17:29:53Z'};

describe('T-2390 a failed backtest job whose results are current is not shown as a failure', () => {
  it('says done anyway, in neutral tone, when a later run covered the session', () => {
    const rows = jobsCard(batch(current)).rows;
    const run = rows.find(r => r.name === 'backtest run');
    expect(run.tone).toBe('info');
    expect(run.status).toMatch(/^Failed .*done anyway: results current, rebuilt /);
    expect(rows.find(r => r.name === 'backtest stale rebuild').tone).toBe('info');
  });
  it('stays red when the results are behind, or the job is not a backtest result job', () => {
    const behind = jobsCard(batch({...current, covered_through: '2026-10-28'})).rows;
    expect(behind.find(r => r.name === 'backtest run').tone).toBe('critical');
    const earlier = jobsCard(batch({...current, run_finished_at: '2026-10-29T12:00:00Z'})).rows;
    expect(earlier.find(r => r.name === 'backtest run').tone).toBe('critical');
    expect(jobsCard(batch(current)).rows.find(r => r.name === 'alert candidates').tone).toBe('critical');
  });
});

describe('T-2390 live 08:55: the after-close chain list uses the same rule', () => {
  it('a chain row for a failed backtest job with current results is neutral', async () => {
    const {afterCloseChainView} = await import('../components/system/model.js');
    const b = batch(current);
    const view = afterCloseChainView({jobs: b.jobs, finished_at: '2026-10-29T13:02:00Z'}, b);
    expect(view.jobs.find(r => r.name === 'backtest run').tone).toBe('info');
    expect(view.jobs.find(r => r.name === 'alert candidates').tone).toBe('critical');
  });
});
