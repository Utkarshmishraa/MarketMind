import {describe, expect, it} from 'vitest';
import {systemHealthLine, systemPillText} from '../components/shell/system-health';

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
