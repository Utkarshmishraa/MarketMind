import {describe, expect, it} from 'vitest';
import {decisionsDownNotice, systemHealthLine, systemPillText} from '../components/shell/system-health';
import {afterCloseChainView} from '../components/system/model';

// T-2132: decisions holds the alert service, so its own outage raised nothing (old code: no such line at all)
describe('the decisions-down line from the web front door', () => {
  const down = {status: 503, message: 'The decisions service is not answering (it may be restarting). Retrying in 5 s.'};
  it('shows when the health read gets the front door 503 naming decisions', () => {
    expect(decisionsDownNotice({operationsErrorInfo: down})).toEqual({text: 'The decisions service is not answering', line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; System > Health has the restart)'});
  });
  it('stays away on an answer, a bad answer, or another service', () => {
    expect(decisionsDownNotice({operationsErrorInfo: null})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 500, message: 'The decisions service failed'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 502, message: 'Operations board answered an unknown schema'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 503, message: 'The MarketMind server is not answering'}})).toBeNull();
    expect(decisionsDownNotice(undefined)).toBeNull();
  });
});

const now = Date.parse('2026-10-22T06:00:00Z');
const operations = {header: {overall: 'DEGRADED', incidents_today: {count: 4}}, computed_at: new Date(now - 2000).toISOString()};

describe('one server verdict for System and the footer', () => {
  it('ignores passing session checks when overall health is degraded', () => {
    expect(systemHealthLine({operations, today: {checks: [{status: 'PASS'}]}}, now))
      .toMatchObject({short: 'System DEGRADED', tone: 'action', text: expect.stringContaining('4 incidents today')});
  });
  it('a failed refresh labels the retained status stale', () => {
    expect(systemHealthLine({operations, operationsError: true}, now))
      .toMatchObject({short: 'System STALE', tone: 'action', text: expect.stringContaining('last status DEGRADED')});
  });
  it('missing health never becomes healthy from passing checks', () => {
    expect(systemHealthLine({today: {checks: [{status: 'PASS'}]}}, now))
      .toMatchObject({short: 'System UNAVAILABLE', tone: 'action'});
  });
  it('the panel pill keeps one short form per verdict (fixed width, never a bare word that grows)', () => {
    expect(['System …', 'System OK', 'System DEGRADED', 'System FAULT', 'System UNAVAILABLE', 'System STALE'].map(systemPillText))
      .toEqual(['…', 'OK', '!', '✕', '—', '!']);
  });
});

describe('T-2072 after-close chain summary', () => {
  it('maps every job result, the chain end time, and the server close line', () => {
    const view = afterCloseChainView({
      jobs: [{job: 'history_archive', status: 'SUCCESS', finished_at: '2026-10-29T12:05:00Z'}],
      finished_at: '2026-10-29T12:05:00Z',
      close_line: 'Machine can close at ~17:35 IST: the chain has ended.',
    });
    expect(view.available).toBe(true);
    expect(view.jobs).toHaveLength(1);
    expect(view.jobs[0]).toMatchObject({name: 'history archive', tone: 'ok'});
    expect(view.jobs[0].ran).toContain('Last run');
    expect(view.finished).toContain('29 Oct 2026, 17:35 IST');
    expect(view.closeLine).toBe('Machine can close at ~17:35 IST: the chain has ended.');
  });

  it('says not run yet when the chain summary is missing', () => {
    expect(afterCloseChainView(null)).toEqual({available: false, jobs: [], finished: null, closeLine: null});
  });
});
