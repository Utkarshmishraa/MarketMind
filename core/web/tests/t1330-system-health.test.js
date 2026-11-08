import {describe, expect, it} from 'vitest';
import {decisionsDownNotice} from '../components/shell/system-health';
import {headerReadiness} from '../lib/readiness';
import {shellHealth} from '../lib/shell-health';
import {servedReadiness} from './support/served-readiness.js';

// T-2132: decisions holds the alert service, so its own outage raised nothing (old code: no such line at all)
describe('the decisions-down line from the web front door', () => {
  const down = {status: 503, message: 'The ideas service is not answering (it may be restarting). Retrying in 5 s.'};
  it('shows when the health read gets the front door 503 naming decisions', () => {
    expect(decisionsDownNotice({operationsErrorInfo: down})).toEqual({text: 'The ideas service is not answering', line: 'ideas, alerts and the Desk are not updating until it answers again (retrying; its card on System › Health has the restart)'});
  });
  it('stays away on an answer, a bad answer, or another service', () => {
    expect(decisionsDownNotice({operationsErrorInfo: null})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 500, message: 'The ideas service failed'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 502, message: 'Operations board answered an unknown schema'}})).toBeNull();
    expect(decisionsDownNotice({operationsErrorInfo: {status: 503, message: 'The broker service is not answering'}})).toBeNull();
    expect(decisionsDownNotice(undefined)).toBeNull();
  });
});

// T-2507 (design 8.1): the Ready chip replaced the System pill. T-2509 W: its one verdict is the server's header.readiness,
// passed through the lean view; the board's old overall / causes are not read (old code: a FAULT overall with no causes
// was "1 to fix: System", computed on the web).
const board = (header) => shellHealth({schema: 'mm.operations_board.v1', computed_at: '2026-10-22T06:00:00Z', header, cards: []});

describe('one server verdict for the Ready chip (was the System pill)', () => {
  it('the served readiness decides; overall and causes are not read', () => {
    expect(headerReadiness(board({overall: 'FAULT', causes: [{id: 'kite', label: 'Kite login', status: 'FAULT'}], readiness: servedReadiness()})))
      .toMatchObject({state: 'ready', word: 'Ready', tone: 'ok'});
    expect(headerReadiness(board({overall: 'OK', readiness: servedReadiness({ban: {level: 'act', words: 'Ban list missing'}})})))
      .toMatchObject({state: 'fix', word: '1 to fix: F&O ban list', tone: 'crit'});
    expect(headerReadiness(board({overall: 'FAULT', causes: []}))).toMatchObject({state: 'unknown', word: 'Not checked'});
  });
  it('a failed refresh labels the retained answer as the last known status (never a fresh Ready)', () => {
    const v = headerReadiness(board({readiness: servedReadiness()}), {failed: true});
    expect(v).toMatchObject({stale: true, tone: 'act'});
    expect(v.title).toMatch(/^Last known status \(the latest check failed\)/);
  });
  it('missing health never becomes ready', () => {
    expect(headerReadiness(null, {failed: true})).toMatchObject({state: 'unknown', word: 'Ready: not known', tone: 'act'});
    expect(headerReadiness(null, {pending: true})).toMatchObject({state: 'pending', word: 'Checking…'});
    expect(headerReadiness({schema: 'x'}, {}).word).not.toBe('Ready');
  });
});
