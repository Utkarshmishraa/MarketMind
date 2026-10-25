// T-1715: the premarket plan's `rebuilding: true` answer (T-1677: a plan up to 30 min old while one rebuild runs) is asked
// again ONCE ~5 s later with a fresh read, on the Dashboard (query-core premarketPlan) and the Desk (useDeskReads plan).
// Old code: the Dashboard kept the old plan until its next 5-min poll, the Desk until its next 1-min poll. No loop: a
// second rebuilding answer for the same stale plan waits for the normal period. SIMULATED plan bodies.
import {afterEach, describe, expect, it} from 'vitest';
import {REBUILD_RETRY_MS, rebuildRetry} from '../lib/poll-cadence';
import {publishShellSession} from '../lib/shell-session';
import {datasetQuery} from '../hooks/query-core';
import {deskReadMaxAge, deskReadPeriod} from '../components/desk/useDeskReads';

const LIVE = {mode: 'LIVE', label: 'In session', session: 'ACTIVE', trading_day: true};
const stale = (asOf) => ({rebuilding: true, as_of: asOf, session_plan: null});
const fresh = {rebuilding: false, as_of: '2026-10-26T09:01:00+05:30'};
afterEach(() => publishShellSession(null));

describe('rebuildRetry (lib/poll-cadence)', () => {
  it('retries a rebuilding answer once, then waits for the normal period', () => {
    const r = rebuildRetry();
    const a = stale('2026-10-26T08:40:00+05:30');
    expect(r.period(a, 300_000)).toBe(REBUILD_RETRY_MS);
    expect(r.period(a, 300_000)).toBe(REBUILD_RETRY_MS);   // the same answer asked again: still the retry
    expect(r.freshRead()).toBe(true);                       // the retry read skips another tab's shared copy
    expect(r.freshRead()).toBe(false);
    expect(r.period({...a}, 300_000)).toBe(300_000);        // still rebuilding, same plan: no second retry (no loop)
    expect(r.period(fresh, 300_000)).toBe(300_000);
    expect(r.period(stale('2026-10-26T09:10:00+05:30'), 300_000)).toBe(REBUILD_RETRY_MS);   // a later stale plan: once more
  });
  it('never shortens a plain answer', () => {
    const r = rebuildRetry();
    expect(r.period(fresh, 60_000)).toBe(60_000);
    expect(r.period(undefined, 60_000)).toBe(60_000);
    expect(r.freshRead()).toBe(false);
  });
});

describe('the plan readers use it', () => {
  it('Dashboard: premarketPlan asks again 5 s after rebuilding:true with a fresh read', () => {
    publishShellSession(LIVE);
    const q = datasetQuery('premarketPlan');
    const body = stale('2026-10-26T08:41:00+05:30');
    expect(q.refetchInterval({state: {data: body}})).toBe(REBUILD_RETRY_MS);
    expect(q.refetchInterval({state: {data: fresh}})).toBe(300_000);
  });
  it('Desk: the plan source asks again 5 s after rebuilding:true; other sources keep their period', () => {
    publishShellSession(LIVE);
    const body = stale('2026-10-26T08:42:00+05:30');
    expect(deskReadPeriod('plan', body)).toBe(REBUILD_RETRY_MS);
    expect(deskReadMaxAge('plan')).toBe(0);
    expect(deskReadPeriod('plan', {...body})).toBe(60_000);
    expect(deskReadPeriod('budget', body)).not.toBe(REBUILD_RETRY_MS);
  });
});
