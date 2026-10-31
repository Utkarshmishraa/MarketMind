// T-2507 (design 8.1 Readiness): System › Checks retires; every check it ran is a System › Health item with the SAME
// pass rule (lib/readiness.js, moved from components/session/model.js), one test per check below. Each test fails on the
// old code: Health had no calendar, data, cash-read, services-check or recorder item, and its ban-list item read only
// batch-health (no previous-day warning, no NSE fetch attempts). SIMULATED bodies, a fixed clock and the real
// config/context answer (tests/support/config-context.js).
import {describe, expect, it} from 'vitest';
import {banCheck, calendarCheck, cashCheck, checkItem, dataCheck, routineAt, sessionChecks, readiness} from '../lib/readiness.js';
import {banItem, calendarItem, cashReadItem, dataItem, healthSummary, kiteItem, recorderItem, servicesItem} from '../components/system/health-summary.js';
import {configContext} from './support/config-context.js';

const REAL = configContext();
const config = {schedule: REAL.schedule, calendar: REAL.calendar, staleSeconds: 120, facts: {minDaysToExpiry: 1, misFo: '15:26', banSlots: ['08:05', '17:30']}};
const IST = (d, t) => Date.parse(`${d}T${t}:00+05:30`);
const DAY = '2026-10-29';   // a Thursday session
const at = t => IST(DAY, t);
const routine = t => routineAt(config, at(t));
const byId = items => Object.fromEntries(items.map(x => [x.id, x]));

describe('the before-you-trade checks as Health items (one rule each, was System › Checks)', () => {
  it('Kite login: logged in passes; expired is act now with the login; the same kiteState rule as the old check', () => {
    expect(kiteItem({kite: {connected: true, hasApiKey: true}, now: at('10:00')})).toMatchObject({level: 'info', state: 'Logged in'});
    expect(kiteItem({kite: {connected: false, hasApiKey: true, tokenExpired: true}, now: at('10:00')}))
      .toMatchObject({level: 'act', action: {kind: 'login'}});
    expect(kiteItem({kite: {connected: true}, dev: true, now: at('10:00')}).level).toBe('info');   // the dev PC never logs in
  });

  it('F&O ban list: today\'s list passes; the previous day\'s in use is a warning; none is act now with Retry / paste', () => {
    const r = routine('09:30');
    const pass = banCheck({state: {check: 'PASS', list: {as_of_date: DAY, source: 'NSE', names: ['SAIL'], count: 1, file_trade_date: DAY}}, routine: r, facts: config.facts});
    expect(banItem({check: pass})).toMatchObject({level: 'info', state: 'Loaded'});
    const warn = banCheck({state: {check: 'WARN', reason: 'today not loaded', fallback: {label: 'previous day’s ban list (28 Oct)', list: {names: ['SAIL'], count: 1}}, attempts: []}, routine: r, facts: config.facts});
    expect(banItem({check: warn})).toMatchObject({level: 'watch', state: 'Yesterday’s in use'});
    const fail = banCheck({state: {check: 'FAIL', reason: 'NSE timed out', attempts: [{attempted_at: '2026-10-29T02:35:00Z', trigger: 'TIMER', status: 'FAILED', error: 'ReadTimeout'}]}, routine: r, facts: config.facts});
    const item = banItem({check: fail});
    expect(item).toMatchObject({level: 'act', state: 'Not loaded', action: {kind: 'ban', label: 'Fix the ban list'}});
    expect(item.lines[0]).toMatch(/^08:05 timer: FAILED \(ReadTimeout\)/);
    expect(item.text).toMatch(/next automatic try 17:30/);
    // no state route and no batch-health answer: fails closed (could not check), never fine
    expect(banItem({check: banCheck({stateError: 'HTTP 502', routine: r, facts: config.facts})}).level).toBe('unknown');
  });

  it('Calendar and expiries: a verified trading day passes and names an expiry today; a weekend needs nothing', () => {
    const facts = {symbols: {NIFTY: {symbol: 'NIFTY', nearest_expiry: DAY, expiries: [DAY, '2026-11-03'], state: 'FRESH'}}};
    const c = calendarCheck({config, routine: routine('10:00'), facts});
    expect(c.state).toBe('PASS');
    expect(calendarItem({check: c})).toMatchObject({level: 'info', state: 'Expiry today'});
    expect(c.lines[0]).toMatch(/^NIFTY expires today/);
    const weekend = calendarCheck({config, routine: routineAt(config, IST('2026-10-31', '10:00')), facts});
    expect(calendarItem({check: weekend})).toMatchObject({level: 'info', state: 'No session today'});
    expect(calendarItem({check: calendarCheck({config, routine: routine('10:00'), facts: null, factsError: 'HTTP 502'})}).state).toBe('Expiries not known');
  });

  it('Today\'s data: a stale quote in session is act now; before the open it waits (not a failure)', () => {
    const facts = {ready_time_ist: '08:30', symbols: {NIFTY: {symbol: 'NIFTY', state: 'FRESH', lot_size: 75, kite_fetched_at: '2026-10-29T02:40:00Z'}}};
    const health = {minute_history_data: {session: '2026-10-28', state: 'SYNCED', files_total: 10, files_with_session: 10}};
    const chain = {date: DAY, symbols: {NIFTY: {last: '2026-10-29T04:59:00Z'}}};
    const quote = iso => ({indices: [{symbol: 'NIFTY', timestamp: iso}]});
    const fresh = dataCheck({config, routine: routine('10:30'), now: at('10:30'), facts, health, indices: quote('2026-10-29T04:59:50Z'), chainSnapshots: chain, today: null});
    expect(dataItem({check: fresh})).toMatchObject({level: 'info', state: 'Today’s'});
    const stale = dataCheck({config, routine: routine('10:30'), now: at('10:30'), facts, health, indices: quote('2026-10-29T04:40:00Z'), chainSnapshots: chain, today: null});
    expect(dataItem({check: stale})).toMatchObject({level: 'act', state: 'Not ready'});
    const early = dataCheck({config, routine: routine('08:00'), now: at('08:00'), facts, health, indices: null, chainSnapshots: null, today: null});
    expect(dataItem({check: early}).level).not.toBe('act');
  });

  it('Start-of-day cash read: read passes (the figure is never shown here); not read after the pre-open is act now', () => {
    const read = cashCheck({risk: {equity: 250000, capital: {base: 250000, as_of: '2026-10-29T03:31:00Z'}}, routine: routine('10:00')});
    expect(cashReadItem({check: read})).toMatchObject({level: 'info', state: 'Read'});
    expect(cashReadItem({check: read}).text).not.toMatch(/₹|250,000|2,50,000/);
    const missing = cashCheck({risk: {equity: null, unavailable: {base: 'Kite session not valid'}}, routine: routine('10:00')});
    expect(cashReadItem({check: missing})).toMatchObject({level: 'act', state: 'Not read', action: {kind: 'login'}});
    expect(cashReadItem({check: cashCheck({risk: {equity: null}, routine: routine('08:00')})}).state).toBe('Before the pre-open');
  });

  it('Services healthy: the server\'s own check failing makes the Services item act now, naming the part', () => {
    const [svc] = sessionChecks({today: {checks: [{name: 'Services', status: 'FAIL', detail: 'orchestrator degraded, server healthy'}]}});
    expect(svc.state).toBe('FAIL');
    const item = servicesItem({board: {cards: [{id: 'ideas', label: 'Ideas', health: 'OK'}], header: {}}, check: svc});
    expect(item).toMatchObject({level: 'act', state: 'Not healthy'});
    expect(item.text).toContain('Ideas and alerts degraded');
  });

  it('Session recorder: running passes; stopped is act now; unreadable could not check', () => {
    const [, rec] = sessionChecks({today: {checks: [{name: 'Session recorder', status: 'PASS', detail: 'Running'}]}});
    expect(recorderItem({check: rec})).toMatchObject({level: 'info', state: 'Recording'});
    const [, stopped] = sessionChecks({today: {checks: [{name: 'Session recorder', status: 'FAIL', detail: 'No write for 20 min'}]}});
    expect(recorderItem({check: stopped})).toMatchObject({level: 'act', state: 'Stopped'});
    expect(recorderItem({check: sessionChecks({today: null, error: 'HTTP 500'})[1]}).level).toBe('unknown');
  });
});

describe('the one verdict (lib/readiness.js readiness): the header chip and the Health KPI', () => {
  it('only act-now items block; watch items are said; the worst item names the chip', () => {
    expect(readiness([{id: 'kite', short: 'Kite login', level: 'act'}, {id: 'ai', level: 'watch', title: 'AI'}])).toMatchObject({state: 'fix', word: '1 to fix: Kite login', tone: 'crit'});
    expect(readiness([{id: 'ai', level: 'watch', title: 'AI'}])).toMatchObject({state: 'ready', word: 'Ready · 1 to watch', tone: 'act'});
    expect(readiness([])).toMatchObject({state: 'ready', word: 'Ready', tone: 'ok'});
    expect(readiness([], {pending: true}).state).toBe('pending');
  });
  it('a check maps FAIL to act now, WARN to watch, UNAVAILABLE to could not check, UNKNOWN / PASS / N/A to fine', () => {
    const c = state => checkItem({id: 'x', title: 'X', state, detail: 'd', fix: 'f'}).level;
    expect(['FAIL', 'WARN', 'UNAVAILABLE', 'UNKNOWN', 'PASS', 'N/A'].map(c)).toEqual(['act', 'watch', 'unknown', 'info', 'info', 'info']);
  });
  it('Health holds every check as an item (old code: 8 items, no calendar, data, cash read or recorder)', () => {
    const ids = healthSummary({now: at('10:00')}).items.map(x => x.id);
    for (const id of ['kite', 'ban', 'cal', 'data', 'risk', 'services', 'rec']) expect(ids).toContain(id);
    expect(byId(healthSummary({now: at('10:00')}).items).cal.state).toBe('Checking…');
  });
});
