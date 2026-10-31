// T-1641: the client's session phase reads the server reader's day answer (core/market_schedule.py session_days, served
// in the Orchestrator's config/context answer, T-1208), so Diwali Muhurat on Sun 8 Nov 2026 (NSE/FAOP/76940, NSE/CMTR/76941: pre-open 14:05, normal
// market 14:20, CAS auction 15:15-15:35, F&O to 15:40) is a session with its own times. Before T-1641 schedule.js judged
// the day itself (weekday + holiday list + pending list): Sun 8 Nov was WEEKEND all day, Sat 7 Nov named Mon 9 Nov as the
// next session and Mon 9 Nov morning showed Fri 6 Nov as the last close. Expected values are written out from the
// circulars, never derived from the code. Fixed clock: every call passes its own instant.
import {readFileSync} from 'node:fs';
import path from 'node:path';
import {fileURLToPath} from 'node:url';
import {describe, expect, it} from 'vitest';
import {dayLabel, dayStatus, eraFor, hmText, nearestSession} from '../lib/market-calendar.js';
import {phaseAt} from '../lib/session-phase.js';
import {configContext} from './support/config-context.js';

const here = path.dirname(fileURLToPath(import.meta.url));
const {schedule, rules} = configContext();
const config = {schedule, rules};
const at = (day, hms) => phaseAt(config, Date.parse(`${day}T${hms}+05:30`));

describe('T-1641 Muhurat Sun 8 Nov 2026 on a fixed clock', () => {
  it('Sat 7 Nov: weekend, the next session is the Sunday Muhurat session', () => {
    const sat = at('2026-11-07', '10:00:00');
    expect(sat.id).toBe('WEEKEND');
    expect(sat.next).toBe('2026-11-08');
    expect(dayLabel(sat.next)).toBe('Sun 8 Nov');
  });

  it('Sun 8 Nov 14:30: in session with the Muhurat times', () => {
    expect(at('2026-11-08', '13:00:00').id).toBe('EARLY');
    const early = at('2026-11-08', '13:00:00').times;
    expect([hmText(early.preopen[0]), hmText(early.open)]).toEqual(['14:05', '14:20']);
    const live = at('2026-11-08', '14:30:00');
    expect(live.id).toBe('SESSION');
    expect(live.era).toBe('NSE-MUHURAT-2026');
    expect([hmText(live.times.lastEntry), hmText(live.times.foCont[1])]).toEqual(['15:15', '15:40']);
    expect(at('2026-11-08', '15:20:00').id).toBe('AUCTION');
  });

  it('Sun 8 Nov 16:00: closed, the session of the day is Muhurat', () => {
    const closed = at('2026-11-08', '16:00:00');
    expect(closed.id).toBe('CLOSED');
    expect(closed.closeOf).toBe('2026-11-08');
    expect([dayLabel(closed.date), hmText(closed.times.indexCloseKnown), hmText(closed.times.foCloseKnown)]).toEqual(['Sun 8 Nov', '15:35', '15:40']);
  });

  it('Mon 9 Nov: a regular session whose previous session is Muhurat', () => {
    const early = at('2026-11-09', '08:00:00');
    expect(early.id).toBe('EARLY');
    expect(early.closeOf).toBe('2026-11-08');
    expect(at('2026-11-09', '10:00:00').id).toBe('SESSION');
    const monday = at('2026-11-09', '10:00:00').times;
    expect([hmText(monday.lastEntry), hmText(monday.foCont[1])]).toEqual(['15:15', '15:40']);
    expect(nearestSession(schedule, '2026-11-09', 1)).toBe('2026-11-11');      // Tue 10 Nov holiday
    expect(dayStatus(schedule, '2026-11-10').state).toBe('HOLIDAY');
    expect(eraFor(schedule, '2026-11-09').id).not.toBe('NSE-MUHURAT-2026');
  });

  it('fails closed without the server answer, and holds no calendar rule of its own', () => {
    const noDays = {...config, schedule: {...schedule, session_days: null}};
    expect(phaseAt(noDays, Date.parse('2026-11-09T10:00:00+05:30')).id).toBe('UNVERIFIED');
    expect(phaseAt(noDays, Date.parse('2026-11-07T10:00:00+05:30')).id).toBe('UNVERIFIED');
    const src = readFileSync(path.resolve(here, '../lib/market-calendar.js'), 'utf8');
    expect(src).not.toMatch(/special_sessions_pending_times|calendar\.holidays|weekdayOf\(iso\)\s*;?\s*\n\s*if \(wd/);
  });
});
