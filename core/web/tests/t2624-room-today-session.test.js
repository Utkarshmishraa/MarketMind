// T-2624 (live check Sun 1 Nov 2026): the Desk's Room today said "Rs 21,503 lost today" on a Sunday. That figure was the
// carried open leg's loss if its stop is hit (served `used` = realised net + open legs at their stops), not a loss made
// today. Now a realised loss is "lost today" only on a session day (the served calendar's answer), open risk is "at risk
// if the stop is hit", and a weekend or holiday names no loss of today. SIMULATED data, fixed clocks. Fails on the old
// code (it worded `used` as "lost today" whatever the day).
import {describe, expect, it} from 'vitest';
import {roomToday, sessionToday} from '../lib/room-today.js';
import {roomTodayKpi} from '../components/desk/desk-kpis.js';

const SUNDAY = Date.parse('2026-11-01T06:13:00Z');   // Sun 1 Nov 11:43 IST
const MONDAY = Date.parse('2026-11-02T05:00:00Z');   // Mon 2 Nov 10:30 IST
const sessionDays = {days: {'2026-10-30': 'OPEN', '2026-10-31': 'WEEKEND', '2026-11-01': 'WEEKEND', '2026-11-02': 'OPEN', '2026-11-04': 'HOLIDAY'}};
// the carried NIFTY 23000 CE, 195 qty, stop 22: no closed trade today, the open leg's loss at its stop is the whole `used`
const room = over => ({limit: null, used: 21503.4, left: null, losses_in_a_row: null, warn_at: null, state: 'NO_LIMIT', source: 'owner setting',
  set_at: null, enforcement: 'ADVISORY', blocking: false, reason: null, ...over});
const CARRIED = {realised_net: 0, open_risk: 21503.4, used: 21503.4, room_today: room()};

describe('Room today on a day with no session (T-2624)', () => {
  it('the served calendar answers for the IST day of the clock', () => {
    expect(sessionToday(sessionDays, SUNDAY)).toBe('WEEKEND');
    expect(sessionToday(sessionDays, MONDAY)).toBe('OPEN');
    expect(sessionToday(null, SUNDAY)).toBeNull();
  });
  it('Sunday with a carried open leg: no loss of today, the open risk said as such', () => {
    const k = roomTodayKpi({riskDay: CARRIED, sessionDays, at: {riskDay: SUNDAY}, err: {}}, SUNDAY);
    expect(k.value).toBe('No session today');
    expect(k.change).toBe('₹21,503 at risk if the stop is hit');
    expect(k.state).toBe('info');
    expect(`${k.value} ${k.change}`).not.toMatch(/lost today/);
  });
  it('a limit set on a holiday: the limit is named, never as room used today', () => {
    const r = roomToday({...CARRIED, room_today: room({limit: 30000, left: 8496.6, warn_at: 22500, state: 'OK'})}, {session: 'HOLIDAY'});
    expect([r.value, r.change, r.tone]).toEqual(['No session today (holiday)', '₹21,503 at risk if the stop is hit · limit ₹30,000', 'info']);
  });
  it('an unknown day (calendar not served) never calls anything a loss of today', () => {
    expect(roomToday(CARRIED, {session: null}).change).toBe('₹21,503 at risk if the stop is hit');
  });
});

describe('Room today on a session day (T-2624)', () => {
  it('a realised loss from closed trades is "lost today"; the open risk stays apart', () => {
    const day = {realised_net: -2350.4, open_risk: 1200, room_today: room({used: 3550.4, losses_in_a_row: 1})};
    const k = roomTodayKpi({riskDay: day, sessionDays, at: {riskDay: MONDAY}, err: {}}, MONDAY);
    expect([k.value, k.change]).toEqual(['No limit set', '₹2,350 lost today · ₹1,200 at risk if the stop is hit · 1 loss in a row']);
  });
  it('with a limit: what is left, then the loss and the risk', () => {
    const day = {realised_net: -4000, open_risk: 1000, room_today: room({limit: 10000, used: 5000, left: 5000, warn_at: 7500, state: 'OK'})};
    expect(roomToday(day, {session: 'OPEN'})).toMatchObject({value: '₹5,000 left',
      change: 'of ₹10,000 · ₹4,000 lost today · ₹1,000 at risk if the stop is hit', tone: 'ok'});
  });
  it('a day in profit is not a loss', () => {
    expect(roomToday({realised_net: 900, open_risk: 0, room_today: room({used: 0})}, {session: 'OPEN'}).change).toBe('');
  });
});
