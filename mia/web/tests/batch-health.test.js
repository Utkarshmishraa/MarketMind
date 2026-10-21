import { afterEach, describe, expect, it, vi } from 'vitest';

import { getBatchHealth } from '../lib/api-client.js';
import { banListHint, batchAlertLines, schedulerJobCards } from '../lib/batch-health.js';

// T-216: shape of /api/orchestrator/batch-health after the 5 Oct 03:11 IST failure.
const HEALTH = {
  observed_at: '2026-10-05T02:00:00+00:00',
  jobs: [
    {job: 'market_events', module: 'market_events.cli', session: '2026-10-01', status: 'FAILED', attempts: 3, exit_code: 2,
      reason: 'exit code 2', started_at: '2026-10-04T21:30:00+00:00', finished_at: '2026-10-04T21:41:46+00:00', last_success_session: null},
    {job: 'scoreboard', module: 'replay_lab.tools.scoreboard', session: '2026-10-01', status: 'SUCCESS', attempts: 1, exit_code: 0,
      reason: null, started_at: null, finished_at: null, last_success_session: '2026-10-01'},
  ],
  ban_list: {session: '2026-10-05', trading_day: true, loaded: false,
    manual_load: {method: 'POST', path: '/api/orchestrator/ban-list', body: {as_of: '2026-10-05', source: 'MANUAL'}}},
  alerts: [
    {severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'market_events', at: '2026-10-04T21:41:46+00:00', attempts: 3,
      reason: 'exit code 2', sources_unavailable: ['nse_fo_ban'], message: 'market_events failed'},
    {severity: 'WARNING', kind: 'SOURCE_UNAVAILABLE', job: 'market_events', source: 'nse_fo_ban', at: null, attempts: null,
      reason: 'ReadTimeout', message: 'nse_fo_ban is UNAVAILABLE'},
  ],
};

afterEach(() => {
  vi.restoreAllMocks();
  vi.unstubAllGlobals();
});

describe('batch health (T-216)', () => {
  it('lists job, IST time, attempts and reason for each alert', () => {
    const [incident, warning] = batchAlertLines(HEALTH);
    expect(incident.severity).toBe('INCIDENT');
    expect(incident.summary).toBe('Market-data archive: failed with exit code 2; data source NSE F&O ban list unavailable; reported 5 Oct 2026, 03:11 IST.');
    expect(incident.summary).toContain('IST');
    expect(incident.summary).not.toContain('attempt(s)');
    expect(incident.summary).not.toContain('nse_fo_ban');
    expect(warning.severity).toBe('WARNING');
    expect(warning.summary).toBe('Market-data archive: data source NSE F&O ban list is unavailable.');
    expect(batchAlertLines(null)).toEqual([]);
  });

  it('turns runner prose into one plain sentence and shows the next retry in IST', () => {
    const [incident] = batchAlertLines({alerts: [{severity: 'INCIDENT', kind: 'BATCH_JOB_FAILED', job: 'market_events',
      at: '2026-10-19T00:00:00Z', reason: 'job exited 0 but reported no result (it may have produced nothing); attempt 2 failed',
      next_attempt_at: '2026-10-19T01:16:00Z'}]});
    expect(incident.summary).toBe('Market-data archive: finished without a result record; reported 19 Oct 2026, 05:30 IST; next try 06:46.');
    expect(incident.summary).not.toMatch(/attempt 2|produced nothing|job exited/);
  });

  it('points to the Batch-page ban-list panel only when today\'s list is missing', () => {
    expect(banListHint(HEALTH)).toContain('Load F&O ban list');
    expect(banListHint(HEALTH)).not.toContain('curl');
    expect(banListHint(HEALTH)).toContain('2026-10-05');
    expect(banListHint({ban_list: {...HEALTH.ban_list, loaded: true}})).toBeNull();
    expect(banListHint({ban_list: {...HEALTH.ban_list, trading_day: false}})).toBeNull();
  });

  it('turns scheduler jobs into Batch page cards with the failure reason', () => {
    const [failed, ok] = schedulerJobCards(HEALTH);
    expect(failed.status).toBe('FAILED');
    expect(failed.error).toContain('after 3 attempt(s): exit code 2');
    expect(failed.duration_ms).toBe(706000);
    expect(ok.error).toBeNull();
    expect(ok.duration_ms).toBeNull();
  });

  it('reads the Orchestrator batch-health endpoint', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => ({ ok: true, json: async () => HEALTH })));
    const body = await getBatchHealth();
    expect(body.alerts).toHaveLength(2);
    expect(String(fetch.mock.calls[0][0])).toContain('/api/orchestrator/batch-health');
  });
});
