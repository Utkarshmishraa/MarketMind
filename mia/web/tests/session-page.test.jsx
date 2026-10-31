import { readFileSync } from 'node:fs';
import { fileURLToPath } from 'node:url';
import { tradingSessions } from '../lib/market-calendar.js';
import path from 'node:path';
import { describe, expect, it } from 'vitest';
import { renderToStaticMarkup } from 'react-dom/server';
import { QueryClient, QueryClientProvider } from '@tanstack/react-query';
import { machineRole } from '../components/session/server-config.js';
import { configContext } from './support/config-context.js';
import { SYSTEM_KEYS } from '../hooks/useSystem';
import {
  attemptLine, banCheck, buildChecks, calendarCheck, CHECK_SLOTS, cashCheck, controlRows, dataCheck, expiryKind, kiteCheck, NEVER_FROM_BROWSER,
  readiness, readMark, READ_STEPS, riskRows, routineAt, sessionChecks, serviceHealthLines, serviceSummary, SERVICE_LABELS, validateBanPaste,
} from '../components/session/model.js';
import { LEARN, readLearn, writeLearn, LEARN_KEY } from '../components/session/teaching.js';
import Session, { BAN_FETCH_PATH, banFetchMessage, noteBody, noteView, ReadinessSummary, READ_PATHS, retryBanFetch, SessionView } from '../components/session/Session.jsx';
import AfterMount from '../components/ui/AfterMount.jsx';
import { auctionWhy } from '../components/shell/teaching.js';
// T-1227: the containers read through React Query hooks, so a render needs a client (no request leaves a server render).
const withQuery = el => <QueryClientProvider client={new QueryClient()}>{el}</QueryClientProvider>;

// T-396 Session and checks. Config is the Orchestrator's config/context answer over MIA's REAL files (schedule,
// calendar, risk.yaml, broker_rules.yaml, the batches.yaml ban-list slots; T-1208), so a config change moves these tests
// with it; the machine role is the web server's environment (here: live). Endpoint bodies below are SIMULATED.
const here = path.dirname(fileURLToPath(import.meta.url));
const CONFIG = path.resolve(here, '../../config');
const config = { ...configContext(), machine: machineRole({ env: { MARKETMIND_ROLE: 'live' } }) };
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&quot;/g, '"').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const ist = (day, hms) => Date.parse(`${day}T${hms}+05:30`);
const D = '2026-10-08';   // Thursday, a trading day in the CAS era
const R = (hms, day = D) => routineAt(config, ist(day, hms));
const stamp = (hms, day = D) => new Date(ist(day, hms)).toISOString();

const FACTS = {
  ready_time_ist: '08:35',
  symbols: {
    NIFTY: { symbol: 'NIFTY', lot_size: 65, expiries: ['2026-10-13', '2026-10-19', '2026-10-27', '2026-11-03'], nearest_expiry: '2026-10-13', state: 'FRESH', kite_fetched_at: stamp('08:36:00') },
    BANKNIFTY: { symbol: 'BANKNIFTY', lot_size: 30, expiries: ['2026-10-27', '2026-11-24'], nearest_expiry: '2026-10-27', state: 'FRESH', kite_fetched_at: stamp('08:36:00') },
  },
  config_drift: {},
};
const HEALTH_OK = {
  ban_list: { session: D, trading_day: true, loaded: true },
  sources: [{ source: 'nse_fo_ban', status: 'OK', last_attempt_at: stamp('08:05:10'), last_success_at: stamp('08:05:10'), meta: { trade_date: D, symbols: [] } }],
  jobs: [{ job: 'market_events', module: 'market_events.cli', status: 'SUCCESS' }, { job: 'minute_history', status: 'SUCCESS', last_success_session: '2026-10-07', finished_at: stamp('20:10:00', '2026-10-07') },
    { job: 'backtest_run', status: 'SUCCESS', last_success_session: '2026-10-07' }],
};
const BANLIST_OK = { entries: [], loads: [{ as_of_date: D, source: 'NSE', symbols: '', loaded_at: stamp('08:05:20') }] };
const HEALTH_MISSING = {
  ban_list: { session: D, trading_day: true, loaded: false },
  sources: [{ source: 'nse_fo_ban', status: 'UNAVAILABLE', last_attempt_at: stamp('08:40:30'), error: 'ReadTimeout', meta: { trade_date: '2026-10-07' } }],
  jobs: [{ job: 'market_events', module: 'market_events.cli', status: 'FAILED', session: '2026-10-07', attempts: 3, reason: 'HTTP 503' }],
};
const TODAY_OK = {
  checked_at: stamp('09:04:20'),
  checks: [
    { name: 'Zerodha session', status: 'PASS', detail: 'Valid for today' },
    { name: 'Services', status: 'PASS', detail: 'platform healthy, orchestrator healthy, server healthy, insight healthy, tracker healthy' },
    { name: 'AI analysis (AIAD)', status: 'PASS', detail: 'Available' },
    { name: 'Session recorder', status: 'PASS', detail: 'Last write 10 s ago' },
  ],
  confirmations: {}, notes: 0, screenshots: 0,
};
// T-882 GET /risk-budget shape: no personal risk percent, 1R, daily budget or capital cap; base and live cash are Kite facts.
const REMOVED = 'removed (T-882): no personal rule; no SEBI / NSE / broker source sets a risk percent, daily budget or capital cap, so sizing shows facts only';
const RISK = {
  equity: 342500, equity_source: 'KITE', equity_as_of: stamp('09:02:00'), live_cash: 54773.05, risk_pct: null, one_r: null, daily_limit_r: null, daily_budget_rupees: null,
  max_capital_per_trade_pct: null, max_capital_per_trade_rupees: null, recommended: {}, your_setting: {}, confirmed: false,
  capital: { base: 342500, as_of: stamp('09:02:00'), opening_balance: 342500, collateral: 0, collateral_relation: 'UNVERIFIED', cap_rupees: null, cap_binds: false,
    live_cash: 54773.05, live_cash_as_of: stamp('09:29:00') },
  unavailable: { risk_pct: REMOVED, one_r: REMOVED, daily_limit_r: REMOVED, daily_budget_rupees: REMOVED, max_capital_per_trade_pct: REMOVED, max_capital_per_trade_rupees: REMOVED },
};
const RISK_EMPTY = { equity: null, one_r: null, daily_limit_r: null, daily_budget_rupees: null, live_cash: null, capital: { base: null }, unavailable: { base: 'Kite margins not read yet today', one_r: REMOVED, live_cash: 'Kite live cash unknown' } };

describe('config is read from MIA, not hard-coded', () => {
  it('reads the broker MIS time, the ban timer slots, the evening cutoff and risk facts', () => {
    expect(config.facts.misFo).toBe('15:26');
    expect(config.facts.planExit).toBe('15:15');
    expect(config.facts.minDaysToExpiry).toBe(1);
    expect(config.facts.banExempt).toContain('NIFTY');
    // T-1203: the slots come from the jobs scheduler's one schedule, batches.yaml loop.ban_list_slots_ist (the old
    // mia-ban-list.timer is deleted and was never in the Docker web image, so the page showed no slots there)
    const loop = readFileSync(path.join(CONFIG, 'batches.yaml'), 'utf8').match(/^\s+ban_list_slots_ist:\s*\[([^\]]*)\]/m)[1];
    expect(config.facts.banSlots).toEqual(loop.split(',').map(s => s.trim().replace(/"/g, '')).sort());
    expect(config.facts.banSlots).toContain('07:30');
    expect(config.facts.banSlots.length).toBeGreaterThan(1);
    expect(config.facts.banEveningCutoff).toBe('16:00');
    expect(config.schedule.eras.length).toBeGreaterThan(0);
    expect(config.calendar.holidays).toContain('2026-10-20');
  });
  it('machine role: environment, mia.conf, live-machines list; nothing found is "not set", never guessed', () => {
    expect(machineRole({ env: { MARKETMIND_ROLE: 'dev' } }).role).toBe('dev');
    expect(machineRole({ env: {}, miaConf: 'MIA_ROLE=live\n' }).role).toBe('live');
    expect(machineRole({ env: {}, liveMachines: '# x\nTRADER-PC\n', hostname: 'trader-pc' }).role).toBe('live');
    expect(machineRole({ env: {}, hostname: 'other' }).role).toBe(null);
  });
});

describe('routine phases (live from 06:00 on a trading day)', () => {
  it('before 06:00 the checks wait; from 06:00 they are live', () => {
    expect(R('05:30:00').id).toBe('OVERNIGHT');
    expect(R('05:30:00').live).toBe(false);
    expect(R('05:30:00').text).toMatch(/go live at 06:00/);
    expect(R('06:00:00').id).toBe('LIVE');
    expect(R('08:45:00').text).toMatch(/Checks live from 06:00 · pre-open 09:00 · opens 09:15/);
    expect(R('11:42:00').live).toBe(true);
  });
  it('after the F&O close: readings stay, tomorrow goes live at 06:00', () => {
    const r = R('16:00:00');
    expect(r.id).toBe('CLOSED');
    expect(r.text).toMatch(/checks for Fri 9 Oct go live at 06:00/);
  });
  it('holiday: no checks, the next session named (Tue 20 Oct 2026 → Wed 21 Oct)', () => {
    const r = R('08:30:00', '2026-10-20');
    expect(r.id).toBe('HOLIDAY');
    expect(r.text).toMatch(/next session Wed 21 Oct/);
    const checks = buildChecks({ config, routine: r, now: ist('2026-10-20', '08:30:00') });
    expect(checks.map(c => c.id)).toEqual(['cal']);
    expect(checks[0].state).toBe('N/A');
    expect(readiness(checks, r).state).toBe('NO CHECKS');
  });
  it('weekend', () => {
    expect(R('10:00:00', '2026-10-10').id).toBe('WEEKEND');
  });
});

describe('1. Kite login', () => {
  const r = R('08:52:00');
  it('PASS only from the profile call, with the 06:00-next-day expiry', () => {
    const c = kiteCheck({ status: { tokenValid: true }, readAt: stamp('08:52:00'), routine: r });
    expect(c.state).toBe('PASS');
    expect(c.detail).toMatch(/verified by a Kite profile call/);
    expect(c.detail).toMatch(/expires 06:00 Fri 9 Oct/);
    expect(c.detail).not.toMatch(/00:00|midnight/);
  });
  it('FAIL names what stops: Kite cash and lots UNAVAILABLE, fix on the live PC', () => {
    const c = kiteCheck({ status: { tokenValid: false, tokenExpired: true, hasAccessToken: true }, readAt: stamp('08:52:00'), routine: r });
    expect(c.state).toBe('FAIL');
    expect(c.consequence).toMatch(/Kite cash and the lots it allows read UNAVAILABLE/);
    expect(c.consequence).not.toMatch(/1R/);
    expect(c.fix).toMatch(/live PC only/);
  });
  it('unreadable status: UNAVAILABLE with Kite cash and lots UNAVAILABLE; Kite down: UNKNOWN', () => {
    const c = kiteCheck({ status: null, error: 'HTTP 502', routine: r });
    expect(c.state).toBe('UNAVAILABLE');
    expect(c.detail).toMatch(/Kite cash and lots UNAVAILABLE/);
    expect(kiteCheck({ status: { tokenValid: false, tokenUnverified: true }, routine: r }).state).toBe('UNKNOWN');
    expect(kiteCheck({ status: { tokenValid: false, hasAccessToken: false }, routine: r }).detail).toMatch(/not logged in/);
  });
  it('development PC: N/A, never log in here', () => {
    const c = kiteCheck({ status: null, machine: { role: 'dev', source: 'x' }, routine: r });
    expect(c.state).toBe('N/A');
    expect(c.detail).toMatch(/never log in here/);
    expect(c.action).toBe(null);
  });
});

describe('2. F&O ban list', () => {
  const facts = config.facts;
  it('PASS from the automatic NSE fetch, with the file header and the trade date', () => {
    const c = banCheck({ health: HEALTH_OK, banList: BANLIST_OK, routine: R('08:52:00'), facts });
    expect(c.state).toBe('PASS');
    expect(c.detail).toMatch(/source NSE fo_secban.csv · trade date 08-OCT-2026 · "Securities in Ban For Trade Date 08-OCT-2026" · fetched \d\d:\d\d · 0 names/);
  });
  it('missing fails closed at any hour of a trading day (T-396: no UNKNOWN before the first fetch), with attempts, Retry NSE fetch and paste', () => {
    const early = banCheck({ health: HEALTH_MISSING, banList: { loads: [] }, routine: R('07:00:00'), facts });
    expect(early.state).toBe('FAIL');
    expect(early.detail).toMatch(/next automatic try 07:30/);   // first morning slot of batches.yaml loop.ban_list_slots_ist (T-411, T-1203)
    const c = banCheck({ health: HEALTH_MISSING, banList: { loads: [] }, routine: R('08:50:00'), facts });
    expect(c.state).toBe('FAIL');
    expect(c.lines.join(' ')).toMatch(/last NSE attempt \d\d:\d\d: UNAVAILABLE \(ReadTimeout\)/);
    expect(c.lines.join(' ')).toMatch(/trade date 07-OCT-2026, not today/);
    expect(c.consequence).toMatch(/fails closed/);
    expect(c.consequence).toMatch(/indices are exempt/);
    expect(c.action).toMatchObject({ kind: 'retry', label: 'Retry NSE fetch', paste: true });
    expect(c.detail).toMatch(/next automatic try 08:55/);   // the last morning slot (T-411 timer, 8 Oct)
    const late = banCheck({ health: HEALTH_MISSING, banList: { loads: [] }, routine: R('09:10:00'), facts });
    expect(late.detail).toMatch(/next automatic try 17:30 \(that one is for the next trading day\)/);
  });
  it('the load ledger count is not shown as a name (it carries a count, not symbols)', () => {
    const c = banCheck({ health: HEALTH_OK, banList: { loads: [{ as_of_date: D, source: 'NSE', symbols: 3, loaded_at: stamp('08:05:20') }] }, routine: R('08:52:00'), facts });
    expect(c.detail).toMatch(/3 names$/);
    expect(c.detail).not.toMatch(/name: 3/);
  });
});

describe('2b. F&O ban list from the Orchestrator state (T-396)', () => {
  const facts = config.facts;
  const LIST = { as_of_date: D, source: 'NSE', count: 4, names: ['AMBUJACEM', 'BANDHANBNK', 'LICHSGFIN', 'SAIL'], file_trade_date: D,
    fetched_at: stamp('08:05:12'), loaded_at: stamp('08:05:12'), source_url: 'https://nsearchives.nseindia.com/content/fo/fo_secban.csv' };
  const FAILED = { attempted_at: stamp('08:05:10'), trigger: 'TIMER', status: 'FAILED', error: 'ReadTimeout after 1 attempt(s)', file_trade_date: null, count: null };
  const STATE_FAIL = { today: D, trading_day: true, check: 'FAIL', reason: 'no F&O ban list stored for 2026-10-08', list: null,
    attempts: [{ ...FAILED, attempted_at: stamp('08:40:05'), error: 'HTTP 403 after 1 attempt(s)' }, FAILED], retry: { wait_seconds: 0 } };
  it('PASS names the source, the file\'s trade date, the fetch time, the count and the names', () => {
    const c = banCheck({ state: { today: D, trading_day: true, check: 'PASS', list: LIST, attempts: [] }, routine: R('08:52:00'), facts });
    expect(c.state).toBe('PASS');
    expect(c.detail).toMatch(/^source NSE fo_secban.csv · "Securities in Ban For Trade Date 08-OCT-2026" · fetched \d\d:\d\d · 4 names: AMBUJACEM, BANDHANBNK, LICHSGFIN, SAIL$/);
  });
  it('a pasted list says so', () => {
    const c = banCheck({ state: { today: D, check: 'PASS', list: { ...LIST, source: 'MANUAL', count: 0, names: [] }, attempts: [] }, routine: R('08:52:00'), facts });
    expect(c.detail).toMatch(/^source MANUAL \(pasted\) · "Securities in Ban For Trade Date 08-OCT-2026" · loaded \d\d:\d\d · 0 names$/);
  });
  it('FAIL lists every attempt with its error and offers Retry NSE fetch and paste', () => {
    const c = banCheck({ state: STATE_FAIL, routine: R('08:50:00'), facts });
    expect(c.state).toBe('FAIL');
    expect(c.lines).toEqual([expect.stringMatching(/^\d\d:\d\d timer: FAILED \(HTTP 403 after 1 attempt\(s\)\)$/), expect.stringMatching(/^\d\d:\d\d timer: FAILED \(ReadTimeout after 1 attempt\(s\)\)$/)]);
    expect(c.action).toMatchObject({ kind: 'retry', label: 'Retry NSE fetch', paste: true });
    expect(c.consequence).toMatch(/fails closed/);
    const wait = banCheck({ state: { ...STATE_FAIL, retry: { wait_seconds: 42 } }, routine: R('08:50:00'), facts });
    expect(wait.lines.join(' ')).toMatch(/possible in 42 s/);
  });
  it('fails closed: a PASS for another day, an empty attempt list, an unreadable state', () => {
    expect(banCheck({ state: { today: '2026-10-07', check: 'PASS', list: { ...LIST, as_of_date: '2026-10-07' }, attempts: [] }, routine: R('08:52:00'), facts }).state).toBe('FAIL');
    expect(banCheck({ state: { ...STATE_FAIL, attempts: [] }, routine: R('06:30:00'), facts }).lines).toEqual(['no fetch attempt recorded since the previous evening']);
    expect(banCheck({ state: null, stateError: 'HTTP 500', health: null, banList: null, routine: R('09:00:00'), facts }).state).toBe('UNAVAILABLE');
    expect(banCheck({ state: { today: D, check: 'N/A', reason: 'not a trading day (exchange calendar)' }, routine: R('09:00:00'), facts }).state).toBe('N/A');
  });
  it('previous day list in use (user 9 Oct 2026): WARN, amber, with the label; readiness is not a failure', () => {
    const label = "previous day's ban list (07 Oct) — today's not loaded yet";
    const state = { ...STATE_FAIL, check: 'WARN', reason: label, basis: 'PREVIOUS_DAY',
      fallback: { as_of_date: '2026-10-07', label, list: { ...LIST, as_of_date: '2026-10-07', count: 1, names: ['SAIL'] } } };
    const c = banCheck({ state, routine: R('08:50:00'), facts });
    expect(c.state).toBe('WARN');
    expect(c.detail).toMatch(/^previous day's ban list \(07 Oct\) — today's not loaded yet · source NSE fo_secban.csv · 1 name: SAIL/);
    expect(c.consequence).toMatch(/previous trading day's list until today's loads/);
    expect(c.action).toMatchObject({ kind: 'retry', label: 'Retry NSE fetch' });
    expect(readiness([{ state: 'PASS', title: 'a' }, c], R('09:30:00'))).toMatchObject({ state: 'PASS' });
    expect(readiness([{ state: 'PASS', title: 'a' }, c], R('09:30:00')).text).toMatch(/WARN F&O ban list for today/);
    // batch-health fallback (no state route): same WARN with the label
    const viaHealth = banCheck({ health: { ...HEALTH_MISSING, ban_list: { ...HEALTH_MISSING.ban_list, fallback: { as_of_date: '2026-10-07', label } } },
      banList: { loads: [] }, routine: R('08:50:00'), facts });
    expect(viaHealth.state).toBe('WARN');
    expect(viaHealth.detail).toMatch(/^previous day's ban list \(07 Oct\)/);
    // nothing usable: still FAIL (fails closed)
    expect(banCheck({ state: { ...STATE_FAIL, fallback: null }, routine: R('08:50:00'), facts }).state).toBe('FAIL');
  });
  it('attempt lines name the trigger, the file date and the count', () => {
    expect(attemptLine({ attempted_at: stamp('17:30:05', '2026-10-07'), trigger: 'RETRY', status: 'OK', file_trade_date: '2026-10-07', count: 1 }))
      .toMatch(/^\d\d:\d\d Retry NSE fetch: OK · file trade date 07-OCT-2026 · 1 name$/);
  });
  it('buildChecks passes the state to the ban check', () => {
    const checks = buildChecks({ config, routine: R('08:52:00'), now: ist(D, '08:52:00'), banState: { today: D, check: 'PASS', list: LIST, attempts: [] } });
    expect(checks.find(c => c.id === 'ban').state).toBe('PASS');
  });
  it('Retry NSE fetch posts once to the fetch route and reports what NSE answered', async () => {
    const calls = [];
    const ok = { attempt: { status: 'OK', file_trade_date: D, count: 4 }, state: { today: D } };
    const body = await retryBanFetch(async (url, init) => { calls.push([url, init.method]); return { ok: true, json: async () => ok }; });
    expect(calls).toEqual([[expect.stringMatching(/\/api\/orchestrator\/ban-list\/fetch$/), 'POST']]);
    expect(BAN_FETCH_PATH).toBe('/api/orchestrator/ban-list/fetch');
    expect(banFetchMessage(body)).toBe('NSE fo_secban.csv loaded · Securities in Ban For Trade Date 08-OCT-2026 · 4 names');
    expect(banFetchMessage({ attempt: { status: 'FAILED', error: 'HTTP 403 after 1 attempt(s)' } })).toMatch(/FAILED: HTTP 403.*paste is the fallback/);
    expect(banFetchMessage({ attempt: { status: 'OK', file_trade_date: '2026-10-07', count: 1 }, state: { today: D } })).toMatch(/not today \(08-OCT-2026\) · check still FAILS/);
    await expect(retryBanFetch(async () => ({ ok: false, status: 429, json: async () => ({ detail: 'retry in 40 s' }) }))).rejects.toThrow(/NSE fetch not run: retry in 40 s/);
  });
  it('unreadable: UNAVAILABLE (fails closed); not a trading day: N/A', () => {
    expect(banCheck({ health: null, banList: null, healthError: 'HTTP 500', routine: R('09:00:00'), facts }).state).toBe('UNAVAILABLE');
    expect(banCheck({ health: { ban_list: { trading_day: false } }, banList: { loads: [] }, routine: R('09:00:00'), facts }).state).toBe('N/A');
  });
  it('the paste fallback refuses a wrong-date list and a list without its header', () => {
    const wrong = validateBanPaste('Securities in Ban For Trade Date 07-OCT-2026: NIL', D);
    expect(wrong.ok).toBe(false);
    expect(wrong.error).toBe('Refused: the text is for trade date 07-OCT-2026, not today (08-OCT-2026).');
    expect(validateBanPaste('SAIL\nRBLBANK', D).ok).toBe(false);
    const nil = validateBanPaste('Securities in Ban For Trade Date 08-OCT-2026: NIL', D);
    expect(nil).toMatchObject({ ok: true, payload: { symbols: [], as_of: D, source: 'MANUAL' } });
    const two = validateBanPaste('Securities in Ban For Trade Date 08-OCT-2026:\n1,SAIL\n2,RBLBANK', D);
    expect(two.payload.symbols).toEqual(['SAIL', 'RBLBANK']);
    // T-396: The server is asked to refuse it too, so a page left open past midnight cannot load a stale list
    expect(two.payload).toMatchObject({ as_of: D, header_trade_date: D, require_today: true, source: 'MANUAL' });
  });
});

describe('3. Calendar, expiries and events', () => {
  it('weekly and monthly from Kite\'s list, trading days counted, the 20 Oct holiday and the session after it', () => {
    const c = calendarCheck({ config, routine: R('08:52:00'), facts: FACTS, plan: { calendar: { events_today: [] } } });
    expect(c.state).toBe('PASS');
    const all = c.lines.join(' | ');
    expect(all).toMatch(/NIFTY weekly Tue 13 Oct · 4 trading days counting today and the expiry day · then weekly Mon 19 Oct/);
    expect(all).toMatch(/BANKNIFTY monthly Tue 27 Oct/);
    expect(all).toMatch(/Tue 20 Oct is an exchange holiday · next session after it Wed 21 Oct/);
    expect(all).toMatch(/min_days_to_expiry 1 \(risk.yaml\) counts calendar days/);
    expect(all).toMatch(/events today:/);
  });
  it('expiry day: EXPIRES TODAY with no fresh entry, plan exit, MIS and F&O close from config', () => {
    const c = calendarCheck({ config, routine: R('08:52:00', '2026-10-13'), facts: FACTS, plan: null, planError: 'x' });
    expect(c.lines[0]).toBe('NIFTY EXPIRES TODAY · no fresh entry on expiring contracts (risk.yaml min_days_to_expiry 1) · plan exit 15:15 (early_exit.yaml) · Zerodha MIS 15:26 (broker_rules.yaml) · F&O close 15:40');
  });
  // T-1652: the MIS square-off follows the server schedule reader's day answer, not the raw regular-day broker_rules.yaml
  // value. The 8 Nov expiry is a SIMULATED contract (whether an expiry can fall on a Muhurat session is an open rule
  // question, not decided here); 9 Nov is a regular Monday.
  it('expiry on a served special session: Zerodha MIS UNAVAILABLE (no cited notice); regular Monday keeps 15:26', () => {
    const facts = day => ({ ...FACTS, symbols: { NIFTY: { ...FACTS.symbols.NIFTY, expiries: [day, '2026-11-17'], nearest_expiry: day } } });
    const at = (day, hms) => calendarCheck({ config, routine: R(hms, day), facts: facts(day), plan: null, planError: 'x' });
    expect(at('2026-11-07', '10:00:00').state).toBe('N/A');                     // Sat 7 Nov: a weekend
    for (const hms of ['14:30:00', '16:00:00']) {                                 // Sun 8 Nov, Muhurat (NSE/FAOP/76940)
      const c = at('2026-11-08', hms);
      expect(c.state).toBe('PASS');
      expect(c.lines[0]).toMatch(/^NIFTY EXPIRES TODAY .* Zerodha MIS UNAVAILABLE \(Zerodha has not published MIS square-off times for Diwali Muhurat trading\) · F&O close 15:40$/);
      expect(c.lines[0]).not.toMatch(/15:26/);
    }
    expect(at('2026-11-09', '10:00:00').lines[0]).toMatch(/Zerodha MIS 15:26 \(broker_rules.yaml\) · F&O close 15:40$/);
  });
  // T-2180: the server now answers the day's MIS per segment (facts.misToday, market_contracts/broker_mis.py). On a
  // special session with its own cited row the page shows those times with the citation; without one it stays not
  // known. Old behaviour: UNAVAILABLE on every special session, even the cited Muhurat 8 Nov. SIMULATED misToday bodies.
  const MUHURAT_MIS = { day: '2026-11-08', special: true, fo: '15:26', cas_stocks: '15:12', non_cas_stocks: '15:25',
    evidence: [{ url: 'https://zerodha.com/marketintel/bulletin/461711/muhurat-trading', title: 'Zerodha bulletin 461711', retrieved: '2026-10-29' }],
    source: 'mia/config/broker_rules.yaml zerodha.special_sessions' };
  const withMis = misToday => ({ ...config, facts: { ...config.facts, misToday } });
  const muhurat = (cfg, facts = FACTS) => calendarCheck({ config: cfg, routine: routineAt(cfg, ist('2026-11-08', '14:30:00')), facts, plan: null, planError: 'x' });
  it('Muhurat 8 Nov 14:30 with the cited times: every segment shown with its Zerodha citation, the expiry line too', () => {
    const c = muhurat(withMis(MUHURAT_MIS));
    expect(c.lines).toContain('Zerodha MIS square-off today (Diwali Muhurat trading): F&O contracts 15:26 · stocks with F&O 15:12 · other stocks 15:25 (Zerodha bulletin 461711, checked 29 Oct 2026)');
    const expiry = { ...FACTS, symbols: { NIFTY: { ...FACTS.symbols.NIFTY, expiries: ['2026-11-08', '2026-11-17'], nearest_expiry: '2026-11-08' } } };
    expect(muhurat(withMis(MUHURAT_MIS), expiry).lines[0]).toMatch(/Zerodha MIS 15:26 \(Zerodha bulletin 461711, checked 29 Oct 2026\) · F&O close 15:40$/);
  });
  it('Muhurat 8 Nov 14:30 without a cited time: not known, never the regular-day times (fail closed)', () => {
    const notKnown = 'Zerodha MIS square-off today (Diwali Muhurat trading): UNAVAILABLE · Zerodha has not published MIS square-off times for this session; do not assume the regular-day times';
    for (const misToday of [undefined, { ...MUHURAT_MIS, evidence: [] }, { ...MUHURAT_MIS, day: '2026-10-23' },
      { ...MUHURAT_MIS, fo: null, cas_stocks: null, non_cas_stocks: null }]) {
      const lines = muhurat(withMis(misToday)).lines;
      expect(lines).toContain(notKnown);
      expect(lines.join(' ')).not.toMatch(/15:12|15:25/);
    }
    expect(muhurat(withMis({ ...MUHURAT_MIS, cas_stocks: null })).lines).toContain(
      'Zerodha MIS square-off today (Diwali Muhurat trading): F&O contracts 15:26 · stocks with F&O UNAVAILABLE · other stocks 15:25 (Zerodha bulletin 461711, checked 29 Oct 2026)');
  });
  it('closing-auction teaching on a special session names only the cited F&O time, else leaves it out', () => {
    const phase = { times: {} };
    expect(auctionWhy(phase, withMis(MUHURAT_MIS))).toMatch(/squares off F&O MIS positions at about 15:26/);
    expect(auctionWhy(phase, withMis({ ...MUHURAT_MIS, evidence: [] }))).not.toMatch(/squares off/);
    expect(auctionWhy(phase, withMis({ ...MUHURAT_MIS, special: false, evidence: [] }))).toMatch(/about 15:26/);   // regular misFo
  });
  it('a regular day has no special-session MIS line', () => {
    expect(calendarCheck({ config: withMis(MUHURAT_MIS), routine: R('10:00:00', '2026-11-09'), facts: FACTS, plan: null, planError: 'x' }).lines.join(' '))
      .not.toMatch(/MIS square-off today/);
  });
  it('facts unreadable: UNKNOWN with expiries UNAVAILABLE; a year without a verified calendar FAILs closed', () => {
    expect(calendarCheck({ config, routine: R('08:52:00'), facts: null, factsError: 'HTTP 503' }).state).toBe('UNKNOWN');
    // T-1641: an unverified year means the server reader answers no day of it (session_days), not a client-side rule
    const noCal = { ...config, calendar: { ...config.calendar, year: 2025 }, schedule: { ...config.schedule, session_days: { days: {}, special: {} } } };
    expect(calendarCheck({ config: noCal, routine: routineAt(noCal, ist(D, '08:52:00')), facts: FACTS }).state).toBe('FAIL');
  });
  it('helpers', () => {
    expect(expiryKind(FACTS.symbols.NIFTY.expiries, '2026-10-27')).toBe('monthly');
    expect(tradingSessions('2026-10-19', '2026-10-21', config.schedule.session_days)).toBe(2);   // T-2507 audit M3: the one calendar walk
  });
});

describe('4. Data health', () => {
  const base = { config, facts: FACTS, health: HEALTH_OK, today: TODAY_OK,
    chainSnapshots: {date: D, symbols: {NIFTY: {snapshots: 375, last: stamp('10:00:00')}, BANKNIFTY: {snapshots: 375, last: stamp('09:59:00')}}} };
  it('before the open quote age and the chain are UNKNOWN, never FAIL', () => {
    const c = dataCheck({ ...base, routine: R('08:45:00'), now: ist(D, '08:45:00'), indices: null });
    expect(c.state).toBe('UNKNOWN');
    expect(c.lines.join(' ')).toMatch(/Kite quote age: n\/a before 09:00/);
    expect(c.lines.join(' ')).toMatch(/first snapshot after 09:15 \(UNKNOWN until then, not a failure\)/);
    expect(c.lines.join(' ')).toMatch(/holiday list 2026 verified/);
    expect(c.lines.join(' ')).toMatch(/previous-session candles \(Wed 7 Oct\) synced/);
    expect(c.lines.join(' ')).toMatch(/lots BANKNIFTY 30, NIFTY 65|lots NIFTY 65, BANKNIFTY 30/);
  });
  it('in session with fresh quotes: PASS; stale candles: FAIL', () => {
    const now = ist(D, '10:00:05');
    const ok = dataCheck({ ...base, routine: R('10:00:05'), now, indices: { indices: [{ symbol: 'NIFTY', timestamp: stamp('10:00:00') }] } });
    expect(ok.state).toBe('PASS');
    const stale = { ...HEALTH_OK, jobs: [{ job: 'minute_history', last_success_session: '2026-10-05' }] };
    expect(dataCheck({ ...base, health: stale, routine: R('10:00:05'), now, indices: { indices: [{ timestamp: stamp('10:00:00') }] } }).state).toBe('FAIL');
  });
  it('uses verified Windows archive coverage when Docker has no WSL scheduler ledger row', () => {
    const now = ist(D, '10:00:05');
    const dockerHealth = { jobs: [{job: 'minute_history', status: 'NEVER_RUN', last_success_session: null}],
      minute_history_data: {session: '2026-10-07', state: 'SYNCED', files_with_session: 235, files_total: 235, latest_candle_session: '2026-10-07'} };
    const synced = dataCheck({...base, health: dockerHealth, routine: R('10:00:05'), now,
      indices: {indices: [{timestamp: stamp('10:00:00')}]}});
    expect(synced.lines.join(' | ')).toContain('previous-session candles (Wed 7 Oct) synced · Windows history 235/235 archive files');
    expect(synced.state).toBe('PASS');
    const partial = {...dockerHealth, minute_history_data: {...dockerHealth.minute_history_data, state: 'PARTIAL', files_with_session: 234}};
    expect(dataCheck({...base, health: partial, routine: R('10:00:05'), now,
      indices: {indices: [{timestamp: stamp('10:00:00')}]}}).state).toBe('FAIL');
  });
  it('reports the latest chain capture and fails closed when live snapshots go stale or missing', () => {
    const now = ist(D, '10:00:05');
    expect(SYSTEM_KEYS.chainSnapshots(D)).toEqual(['next', '/api/market-insight/snapshots/status', D]);
    const fresh = dataCheck({...base, routine: R('10:00:05'), now});
    expect(fresh.lines.join(' | ')).toContain('chain snapshot 5 s old (captured 10:00:00; stale after 120 s)');
    const stale = dataCheck({...base, routine: R('10:03:00'), now: ist(D, '10:03:00'),
      chainSnapshots: {date: D, symbols: {NIFTY: {snapshots: 2, last: stamp('10:00:00')}}}});
    expect(stale.lines.join(' | ')).toContain('chain snapshot 3 min old');
    expect(stale.state).toBe('FAIL');
    expect(dataCheck({...base, routine: R('10:00:05'), now, chainSnapshots: {date: D, symbols: {}}}).state).toBe('FAIL');
    expect(dataCheck({...base, routine: R('10:00:05'), now, chainSnapshots: {date: '2026-10-07', symbols: {NIFTY: {last: stamp('10:00:00')}}}}).state).toBe('FAIL');
  });
  it('labels stale prices as closed reference readings after the session, not live failures', () => {
    const now = ist(D, '18:00:00');
    const closed = dataCheck({...base, routine: R('18:00:00'), now,
      indices: {indices: [{symbol: 'NIFTY', timestamp: stamp('17:35:05')}]},
      chainSnapshots: {date: D, symbols: {NIFTY: {snapshots: 375, last: stamp('15:29:00')}}}});
    expect(closed.lines.join(' | ')).toContain('Kite quote closed · last 17:35:05 · 24 min old');   // T-1524: 24 min 55 s, floored
    expect(closed.lines.join(' | ')).toContain('Insight chain closed · last 15:29:00 · 2 h 31 min old');
    expect(closed.state).toBe('UNKNOWN');
    expect(closed.detail).toBe('market closed; latest readings are reference only');
  });
});

describe('5-8. Cash read, services, mode, recorder', () => {
  it('cash read: UNKNOWN before the pre-open, FAIL after it, PASS once read', () => {
    expect(cashCheck({ risk: RISK_EMPTY, routine: R('08:30:00') }).state).toBe('UNKNOWN');
    expect(cashCheck({ risk: RISK_EMPTY, routine: R('08:30:00') }).detail).toMatch(/at or after 09:00/);
    expect(cashCheck({ risk: RISK_EMPTY, routine: R('09:30:00') }).state).toBe('FAIL');
    expect(cashCheck({ risk: RISK, routine: R('09:30:00') }).state).toBe('PASS');
    expect(cashCheck({ risk: null, riskError: 'x', routine: R('09:30:00') }).state).toBe('UNAVAILABLE');
  });
  it('recorder age as a clock time; T-2122: no SHADOW mode check (the trading mode is deleted)', () => {
    const checks = sessionChecks({ today: TODAY_OK });
    expect(checks.map(c => c.id)).toEqual(['services', 'rec']);
    const [svc, rec] = checks;
    expect(svc.state).toBe('PASS');
    expect(rec.detail).toMatch(/last write \d\d:\d\d:\d\d/);
    expect(checks.map(c => c.title).join(' ')).not.toMatch(/SHADOW|trading mode/i);
    expect(sessionChecks({ today: null, error: 'HTTP 500' })[0].state).toBe('UNAVAILABLE');
  });
  it('uses page names for service ids and shows degradation causes returned by the health read', () => {
    expect(SERVICE_LABELS).toMatchObject({server: 'Broker connection', insight: 'Market data', orchestrator: 'Ideas and alerts', tracker: 'Trades', ai: 'AI'});
    expect(serviceSummary('platform degraded, orchestrator healthy, server healthy, insight degraded, tracker healthy, ai healthy'))
      .toBe('MarketMind platform degraded · Ideas and alerts healthy · Broker connection healthy · Market data degraded · Trades healthy · AI healthy');
    const lines = serviceHealthLines({platform: 'degraded', required: ['orchestrator', 'server', 'tracker'], orchestrator: 'healthy', server: 'healthy', tracker: 'healthy',
      zerodha: 'expired', zerodha_detail: 'Kite EXPIRED', insight: 'degraded', insight_detail: 'Kite token state: EXPIRED'});
    expect(lines).toEqual(['MarketMind platform: Kite session: Kite EXPIRED', 'Market data: Kite token state: EXPIRED']);
    const [services] = sessionChecks({today: {...TODAY_OK, checks: TODAY_OK.checks.map(row => row.name === 'Services'
      ? {...row, status: 'FAIL', detail: 'platform degraded, insight degraded'} : row)}, serviceHealth: {
      platform: 'degraded', required: ['server'], server: 'healthy', zerodha: 'expired', zerodha_detail: 'Kite token expired',
      insight: 'degraded', insight_detail: 'Insight health returned UNREACHABLE',
    }});
    expect(services.detail).toContain('MarketMind platform degraded · Market data degraded');
    expect(services.lines).toEqual(['MarketMind platform: Kite session: Kite token expired', 'Market data: Insight health returned UNREACHABLE']);
    expect(sessionChecks({today: TODAY_OK, serviceHealthError: 'HTTP 503'})[0].lines).toEqual(['Detailed service reasons unavailable (HTTP 503)']);
  });
  it('readiness: FAIL names the failing check; UNKNOWN is waiting, not a failure; read mark needs every step', () => {
    const checks = [{ id: 'a', title: 'A', state: 'PASS' }, { id: 'b', title: 'Ban', state: 'FAIL' }, { id: 'c', title: 'C', state: 'N/A' }];
    expect(readiness(checks, R('09:05:00'))).toMatchObject({ state: 'FAIL', pass: 1, total: 2 });
    expect(readiness([{ state: 'PASS' }, { state: 'UNKNOWN' }], R('08:30:00')).state).toBe('WAITING');
    expect(readiness([{ state: 'PASS' }], R('09:30:00')).state).toBe('PASS');
    expect(readMark({ confirmations: { zerodha_login: { confirmed_at: stamp('09:07:00') } } })).toBe(null);
    expect(readMark({ confirmations: Object.fromEntries(READ_STEPS.map(s => [s, { confirmed_at: stamp('09:07:00') }])) })).toBe(stamp('09:07:00'));
  });
});

describe('account facts (T-885: facts only, no 1R / daily budget / capital cap rows)', () => {
  it('PC rows: the Kite base with its source, Kite cash with its read time and age, the open risk at the stops', () => {
    const rows = riskRows(RISK, { open_risk: 1653.89, used: 1653.89 }, { routine: R('09:30:00'), now: Date.parse(stamp('09:30:00')) });
    expect(rows.map(r => r.k)).toEqual(['Capital base (Kite)', 'Kite cash now', 'Open risk at the stops']);
    expect(rows[0].v).toMatch(/₹3,42,500.00 = Kite opening balance ₹3,42,500.00 − collateral ₹0.00 \(collateral relation UNVERIFIED\) · read 09:02/);
    expect(rows[1].v).toMatch(/₹54,773.05 · read 09:29 \(1 min ago\)/);
    expect(rows[2].v).toMatch(/₹1,653.89 · from entry to each current stop, charges and slippage included/);
    const all = rows.map(r => `${r.k} ${r.v}`).join(' ');
    expect(all).not.toMatch(/1R|Daily budget|Capital cap|your cap|risk percent|recommended|binding|\d R\b/i);
    expect(riskRows(RISK_EMPTY, null, { routine: R('08:30:00') })[0].v).toMatch(/UNKNOWN until the first margins read/);
    expect(riskRows(RISK_EMPTY, null, { routine: R('09:30:00') })[1].v).toMatch(/UNAVAILABLE · Kite live cash unknown/);
    expect(riskRows(RISK, null, { routine: R('09:30:00'), dayError: 'HTTP 502' })[2].v).toBe('UNAVAILABLE (HTTP 502)');
  });
});

describe('controls: every row of today, honest', () => {
  const input = { overview: { settings: [{ id: 'alerts.budget', value: { options_per_session: 3, staged_ideas_per_session: 4, equity_per_side_per_session: 5 } }, { id: 'engine.mode', display: 'submit' }] },
    today: TODAY_OK, alertCap: { value: 5, choices: [3, 5, 10] }, remoteViewer: false, batch: HEALTH_OK };
  it('keeps all 11 current rows without obsolete Wi-Fi access or forwarding controls', () => {
    const rows = controlRows(input);
    expect(rows).toHaveLength(9);
    expect(rows.map(r => r.id)).not.toContain('forwarding');   // T-1183
    for (const id of ['alert-budget', 'study']) expect(rows.map(r => r.id)).toContain(id);
    expect(rows.find(r => r.id === 'alert-budget').affects).toMatch(/tracked, never shown/);
    expect(rows.find(r => r.id === 'batches').value).toMatch(/backtest cache: last success 2026-10-07/);
  });
  it('the engine mode stays safe; alert cap is available in the owner app', () => {
    const pc = controlRows(input);
    for (const id of NEVER_FROM_BROWSER) expect(pc.find(r => r.id === id).writable).toBe(false);
    expect(pc.filter(r => r.writable).map(r => r.id)).toEqual(['alert-cap']);
    expect(controlRows(input).filter(r => r.writable).map(r => r.id)).toEqual(['alert-cap']);
  });
});

describe('the page', () => {
  const routine = R('08:52:00');
  const checks = buildChecks({ config, routine, now: ist(D, '08:52:00'), kite: { tokenValid: true }, kiteAt: stamp('08:52:00'), health: HEALTH_MISSING, banList: { loads: [] },
    contractFacts: FACTS, plan: null, indices: null, risk: RISK_EMPTY, sessionToday: TODAY_OK });
  const props = { routine, machine: config.machine, checks, ready: readiness(checks, routine), readMark: null, notes: [noteView({ recorded_at: stamp('09:05:00'), category: 'other', text: '[rule / mistake] NIFTY · chased' })],
    notesError: '', screenshots: 0, learn: true, message: '' };
  const handlers = { readAll() {}, retry() {}, pasteBan() {}, saveNote() {}, saveShot() {}, saveCap() {} };
  it('orders the eight checks: Kite, ban, calendar, data, cash, services, mode, recorder', () => {
    expect(checks.map(c => c.id)).toEqual(['kite', 'ban', 'cal', 'data', 'risk', 'services', 'rec']);
  });
  it('PC: why, mark-read, paste fallback, notes, the one control, teaching', () => {
    const html = renderToStaticMarkup(<SessionView {...props} risk={riskRows(RISK_EMPTY, null, { routine })} controls={controlRows({ alertCap: { value: null, choices: [5] } })} handlers={handlers} />);
    const t = text(html);
    expect(t).toMatch(/I read the checks/);
    expect(t).toMatch(/NSE unreachable\? Paste/);
    expect(t).toMatch(/readiness FAIL/);
    expect(html).toMatch(/data-control="alert-cap" data-writable="true"/);
    expect((html.match(/<select/g) || []).length).toBe(2);   // note category + the alert cap
    expect(t).toMatch(/rule \/ mistake · NIFTY · chased/);
    expect(t).toMatch(/Learn A stored token can be dead/);
  });
  it('former phone viewer flags do not hide owner controls or risk values', () => {
    const html = renderToStaticMarkup(<SessionView {...props} phone risk={riskRows(RISK, null, {routine})}
      controls={controlRows({ alertCap: { value: 5, choices: [5] } })} handlers={handlers} />);
    expect(html).toMatch(/<textarea|<form/);
    expect(html).toContain('₹3,42,500.00');
    expect(html).not.toContain('Read-only (remote)');
  });
  it('notes keep the API categories: "rule / mistake" is saved as other with a prefix, symbol optional', () => {
    expect(noteBody('rule / mistake', 'nifty', ' chased ')).toEqual({ category: 'other', text: '[rule / mistake] NIFTY · chased' });
    expect(noteBody('price', '', 'stale')).toEqual({ category: 'price', text: 'stale' });
  });
  it('reads only existing GET routes', () => {
    expect(Object.keys(READ_PATHS)).toContain('banList');
    expect(READ_PATHS.banState).toBe('/api/orchestrator/ban-list/state');
    expect(Object.values(READ_PATHS).join(' ')).not.toMatch(/margins/);
  });
});

describe('one Session layout (T-1198: the v1 Session control and its ?session= switch are retired)', () => {
  const store = () => { const m = new Map(); return { getItem: k => m.get(k) ?? null, setItem: (k, v) => m.set(k, v) }; };
  it('T-910: the server renders only the stable placeholder (the layout mounts in the browser)', () => {
    // A server render at the server's clock and zone hydrated other text (React #418/#423/#425); the e2e spec
    // t1198-v1-retired checks ?session=v1 renders v2 in a real browser.
    expect(renderToStaticMarkup(withQuery(<AfterMount placeholder={<div data-testid="session-placeholder" aria-busy="true" />}><Session config={config} /></AfterMount>)))
      .toBe('<div data-testid="session-placeholder" aria-busy="true"></div>');
  });
  it('learn preference survives a blocked storage', () => {
    const s = store();
    writeLearn(true, s);
    expect(s.getItem(LEARN_KEY)).toBe('on');
    expect(readLearn(s)).toBe(true);
    expect(readLearn({ getItem() { throw new Error('x'); } })).toBe(false);
  });
});

describe('Session teaching', () => {
  it('names the delta-adjusted FutEq open interest used for the F&O ban threshold', () => {
    expect(LEARN.ban).toMatch(/delta-adjusted \(FutEq\) open interest/i);
  });
});

describe('T-663 System readiness card keeps its shape while it loads and settles', () => {
  // one entry per tile: [whole, slot id, state, the tile's markup up to the next tile]
  const tiles = html => html.split(/(?=<li [^>]*data-check-slot=)/).slice(1).map(part => [part, part.match(/data-check-slot="([^"]+)"/)[1], part.match(/data-state="([^"]+)"/)[1], part]);
  it('the slots are the trading-day checklist, in order', () => {
    const at = ist(D, '10:00:00');
    expect(buildChecks({ config, routine: routineAt(config, at), now: at }).map(c => ({ id: c.id, title: c.title }))).toEqual(CHECK_SLOTS);
  });
  it('before mount the compact card draws one LOADING tile per check, not a one-line placeholder that grows on mount', () => {
    const html = renderToStaticMarkup(withQuery(<Session config={config} compact />));
    expect(html).not.toContain('Loading today');
    expect(html).toContain('aria-busy="true"');
    expect(tiles(html).map(m => [m[1], m[2]])).toEqual(CHECK_SLOTS.map(s => [s.id, 'LOADING']));
    expect(html).not.toMatch(/ data-check="/);   // no real check is claimed before a read
  });
  it('every tile has the same face whatever its state: tag, one title line and an explanation slot, text only on attention', () => {
    const routine = routineAt(config, ist(D, '10:00:00'));
    const checks = ['PASS', 'FAIL', 'UNKNOWN', 'WARN'].map((state, i) => ({ id: `c${i}`, title: `Check ${i}`, state, detail: `why ${state}`, lines: state === 'FAIL' ? ['line one'] : [] }));
    const html = renderToStaticMarkup(<ReadinessSummary routine={routine} checks={checks} ready={{ state: 'FAIL' }} />);
    const found = tiles(html);
    expect(found.map(m => m[2])).toEqual(['PASS', 'FAIL', 'UNKNOWN', 'WARN']);
    for (const m of found) expect(m[3].match(/<small[^>]*>/g)).toHaveLength(1);   // the slot exists in every state
    expect(text(found[0][3])).not.toContain('why PASS');
    expect(text(found[2][3])).not.toContain('why UNKNOWN');
    expect(text(found[1][3])).toContain('why FAIL');
    expect(text(found[1][3])).toContain('line one');
    expect(text(found[3][3])).toContain('why WARN');
  });
});
