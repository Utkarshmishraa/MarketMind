// T-1574: the React Desk's pure parts: the acknowledged /
// snoozed alert groups from GET /alerts/acks, and the read-only rule. SIMULATED inputs only.
import {describe, expect, it} from 'vitest';
import {ackState, deskReadOnly, M, V} from '@/components/desk/desk-core';
import {DESK_SOURCES} from '@/components/desk/desk-reads';

describe('T-1574 desk core', () => {
  it('reads acknowledged and snoozed groups; a CRITICAL group is never snoozed', () => {
    const now = Date.parse('2026-10-23T06:00:00Z');
    const a = ackState({acks: [{key: 'g1', acked: true}, {key: 'g2', snoozed: true, snooze_until: '2026-10-23T06:10:00Z'},
      {key: 'g3', snoozed: true, snooze_until: '2026-10-23T06:10:00Z', tier: 'critical'}, {key: 'g4', snoozed: true, snooze_until: '2026-10-23T05:00:00Z'}]}, now);
    expect(a.isAcked({id: 'g1'})).toBe(true);
    expect(a.isAcked({id: 'g2'})).toBe(false);
    expect([a.isSnoozed('g2'), a.isSnoozed('g3'), a.isSnoozed('g4')]).toEqual([true, false, false]);
    expect(ackState(null, now).isAcked({id: 'g1'})).toBe(false);
  });
  it('is read-only on a screen that is neither this PC nor the Tailscale link (phone included, owner 25 Oct)', () => {
    const win = (host, phone = false) => ({location: {hostname: host}, matchMedia: () => ({matches: phone})});
    expect(deskReadOnly(win('127.0.0.1'))).toBe(false);
    expect(deskReadOnly(win('localhost', true))).toBe(false);
    expect(deskReadOnly(win('desk.tailnet.ts.net'))).toBe(false);   // owner 25 Oct: approves through the Tailscale link
    expect(deskReadOnly(win('desk.tailnet.ts.net', true))).toBe(false);   // the owner's phone through the link
    expect(deskReadOnly(win('evil.example'))).toBe(true);
    expect(deskReadOnly(null)).toBe(true);
  });
  it('runs the Desk\'s own modules (imported, not copied)', () => {
    expect(typeof M.buildDesk).toBe('function');
    expect(typeof V.caseHead).toBe('function');
    expect(DESK_SOURCES.monitor.url).toBe('/api/ideas/monitor?mode=live&view=desk');   // T-2524: lib/desk-logic/desk-sources.js
  });
});
