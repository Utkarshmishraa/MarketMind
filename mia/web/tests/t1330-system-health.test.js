import {describe, expect, it} from 'vitest';
import {decisionsDownNotice} from '../components/shell/system-health';
import {headerReadiness} from '../lib/readiness';
import {shellHealth} from '../lib/shell-health';

// T-2132: decisions holds the alert service, so its own outage raised nothing (old code: no such line at all)
describe('the decisions-down line from the web front door', () => {
  const down = {status: 503, message: 'The decisions service is not answering (it may be restarting). Retrying in 5 s.'};
  it('shows when the health read gets the front door 503 naming decisions', () => {
    expect(decisionsDownNotice({operationsErrorInfo: down})).toEqual({text: 'The decisions service is not answering', line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; System › Services and jobs has the restart)'});
  });
  it('stays away on an answer, a bad answer, or another service', () => {
    expect(decisionsDownNotice({operationsErrorInfo: null})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 500, message: 'The decisions service failed'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 502, message: 'Operations board answered an unknown schema'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 503, message: 'The MarketMind server is not answering'}})).toBeNull();
    expect(decisionsDownNotice(undefined)).toBeNull();
  });
});

// T-2507 (design 8.1): the Ready chip replaced the System pill; it keeps the pill's one-server-verdict rules
const board = (header) => shellHealth({schema: 'mm.operations_board.v1', computed_at: '2026-10-22T06:00:00Z', header, cards: []});

describe('one server verdict for the Ready chip (was the System pill)', () => {
  it('a degraded board names what to watch; a fault names what to fix', () => {
    const slow = board({overall: 'DEGRADED', causes: [{id: 'slow', label: 'Slow pages and APIs', status: 'WARN', reason: '/x 3 s'}], incidents_today: {count: 4}});
    expect(headerReadiness(slow)).toMatchObject({state: 'ready', word: 'Ready · 1 to watch', tone: 'act'});
    const fault = board({overall: 'FAULT', causes: [{id: 'kite', label: 'Kite login', status: 'FAULT', reason: 'expired'}]});
    expect(headerReadiness(fault)).toMatchObject({state: 'fix', word: '1 to fix: Kite login', tone: 'crit'});
    // a FAULT the causes do not name is still a fault, never "Ready"
    expect(headerReadiness(board({overall: 'FAULT', causes: []}))).toMatchObject({state: 'fix', word: '1 to fix: System'});
    expect(headerReadiness(board({overall: 'OK', causes: []}))).toMatchObject({state: 'ready', word: 'Ready', tone: 'ok'});
  });
  it('a failed refresh labels the retained answer as the last known status (never a fresh Ready)', () => {
    const ok = board({overall: 'OK', causes: []});
    const v = headerReadiness(ok, {failed: true});
    expect(v).toMatchObject({stale: true, tone: 'act'});
    expect(v.title).toMatch(/^Last known status \(the latest check failed\)/);
  });
  it('missing health never becomes ready', () => {
    expect(headerReadiness(null, {failed: true})).toMatchObject({state: 'unknown', word: 'Ready: not known', tone: 'act'});
    expect(headerReadiness(null, {pending: true})).toMatchObject({state: 'pending', word: 'Checking…'});
    expect(headerReadiness({schema: 'x'}, {}).word).not.toBe('Ready');
  });
  it('uses the board\'s own readiness verdict once it serves one (T-2509)', () => {
    const served = board({overall: 'OK', causes: [], readiness: {state: 'fix', word: '1 to fix: Ban list', tone: 'crit'}});
    expect(headerReadiness(served)).toMatchObject({state: 'fix', word: '1 to fix: Ban list', tone: 'crit'});
  });
});
