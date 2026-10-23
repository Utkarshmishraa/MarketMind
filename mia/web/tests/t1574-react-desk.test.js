// T-1574: the React Desk's pure parts: which Desk /orchestrator shows (the framed one by default), the acknowledged /
// snoozed alert groups from GET /alerts/acks, and the read-only rule. SIMULATED inputs only.
import {describe, expect, it} from 'vitest';
import {deskChoice, saveNewDesk, savedNewDesk, DESK_CHOICE_KEY} from '@/components/desk/desk-switch';
import {ackState, deskReadOnly, M, V} from '@/components/desk/desk-core';

const store = () => { const m = new Map(); return {getItem: k => (m.has(k) ? m.get(k) : null), setItem: (k, v) => m.set(k, String(v))}; };

describe('T-1574 desk switch', () => {
  it('keeps the framed Desk by default; ?desk= wins over the saved choice', () => {
    expect(deskChoice('', false)).toBe('old');
    expect(deskChoice('?desk=new', false)).toBe('new');
    expect(deskChoice('?desk=old', true)).toBe('old');
    expect(deskChoice('?focus=latest', true)).toBe('new');
    expect(deskChoice('?desk=bogus', false)).toBe('old');
  });
  it('saves the choice per browser', () => {
    const s = store();
    expect(savedNewDesk(s)).toBe(false);
    saveNewDesk(true, s);
    expect(s.getItem(DESK_CHOICE_KEY)).toBe('new');
    expect(savedNewDesk(s)).toBe(true);
    saveNewDesk(false, s);
    expect(savedNewDesk(s)).toBe(false);
  });
});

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
  it('is read-only on a phone or a screen that is not this PC', () => {
    const win = (host, phone = false) => ({location: {hostname: host}, matchMedia: () => ({matches: phone})});
    expect(deskReadOnly(win('127.0.0.1'))).toBe(false);
    expect(deskReadOnly(win('localhost', true))).toBe(true);
    expect(deskReadOnly(win('desk.tailnet.ts.net'))).toBe(true);
    expect(deskReadOnly(null)).toBe(true);
  });
  it('runs the Desk\'s own modules (imported, not copied)', () => {
    expect(typeof M.buildDesk).toBe('function');
    expect(typeof V.caseHead).toBe('function');
    expect(M.SOURCES.monitor.url).toBe('/api/orchestrator/monitor?mode=live&view=desk');
  });
});
