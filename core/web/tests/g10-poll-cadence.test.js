// Time-awareness audit G10 (#1, #10 and the web date rules; owner 24 Oct "every process is time-aware"): ONE poll cadence
// from the decisions service's session/mode answer (lib/poll-cadence). Old code: every poll ran at its session period at
// any hour (Trades 1 s prices + 5 s positions all night with a carried position, ~4,300 requests an hour per browser) and
// the Desk / Day replay / ban list / OI timeline held their own weekday and clock rules. Fixed instants only; SIMULATED
// session answers shaped like core/orchestrator/session_mode.py.
import {createRequire} from 'node:module';
import {afterEach, describe, expect, it} from 'vitest';
import {marketPhase, OFF_MARKET_POLL_MS, sessionPeriod} from '../lib/poll-cadence';
import {publishShellSession} from '../lib/shell-session';
import {datasetQuery, periodOf} from '../hooks/query-core';
import {liveQueryOptions} from '../lib/use-live-query';
import {alertsPollMs, ALERTS_POLL_MS} from '../components/alerts-global/model';
import {kitePositionsQuery} from '../hooks/usePersonalTrades';
import {INSIGHT_QUERIES} from '../hooks/useMarketInsight';
import {timelineTicks, timelineWindow} from '../components/market-insight/OiAnalyticsTab.jsx';
import {configContext} from './support/config-context.js';
import {testModeRead} from '../hooks/useTestMode';
import {kiteTodayRead} from '../lib/journal-view';

const require = createRequire(import.meta.url);
const REVIEW = require('../lib/desk-logic/desk-review.js');
const {schedule} = configContext();   // the Orchestrator's config/context answer over MIA's real files
const NIGHT = {mode: 'CLOSED', label: 'Closed', session: 'POST_MARKET', trading_day: true};
const LIVE = {mode: 'LIVE', label: 'In session', session: 'ACTIVE', trading_day: true, closes_in_seconds: 3600};
const OPEN_POS = {items: [{id: 'p1', status: 'OPEN', quantity: 65}], sync: {market: 'OUTSIDE_SESSION_HOURS'}};
const at = (session) => publishShellSession(session);

afterEach(() => publishShellSession(null));

describe('the one poll cadence (lib/poll-cadence)', () => {
  it('reads only the session/mode answer: in session, off-market or unknown', () => {
    for (const mode of ['PRE_OPEN', 'LIVE', 'CLOSING']) expect(marketPhase({mode})).toBe('session');
    for (const mode of ['CLOSED', 'HOLIDAY']) expect(marketPhase({mode})).toBe('off');
    for (const s of [null, undefined, {}, {mode: 'UNKNOWN'}]) expect(marketPhase(s ?? null)).toBe('unknown');
    expect(sessionPeriod(15_000, LIVE)).toBe(15_000);
    expect(sessionPeriod(15_000, NIGHT)).toBe(OFF_MARKET_POLL_MS);
    expect(sessionPeriod(15_000, {mode: 'UNKNOWN'})).toBe(15_000);   // never a guessed "closed"
    expect(sessionPeriod(3_600_000, NIGHT)).toBe(3_600_000);          // a slower poll stays slower
    expect(sessionPeriod(0, NIGHT)).toBe(0);
    expect(sessionPeriod(15_000, NIGHT, 60_000)).toBe(60_000);
  });

  it('#1 Trades: prices 1 s and positions 15 s in session, every 15 min at night with a carried position', () => {
    const prices = datasetQuery('personalPrices'), positions = datasetQuery('personalPositions');
    const pos = {state: {data: OPEN_POS}};
    at(LIVE);
    expect(prices.refetchInterval({state: {}})).toBe(1000);
    expect(positions.refetchInterval(pos)).toBe(15_000);   // lead decision 24 Oct: the load as before
    expect(kitePositionsQuery().refetchInterval()).toBe(15_000);
    at(NIGHT);
    expect(prices.refetchInterval({state: {}})).toBe(OFF_MARKET_POLL_MS);   // old: 1000 at any hour
    expect(positions.refetchInterval(pos)).toBe(OFF_MARKET_POLL_MS);       // old: 5000 with a position open
    expect(kitePositionsQuery().refetchInterval()).toBe(OFF_MARKET_POLL_MS);   // old: 15 s (a server -> Kite read)
    // requests an hour of the Trades page's own polls at night: was 3,600 + 720 + 240
    const perHour = ms => 3_600_000 / ms;
    expect(perHour(prices.refetchInterval({state: {}})) + perHour(positions.refetchInterval(pos)) + perHour(kitePositionsQuery().refetchInterval())).toBe(12);
  });

  it('#10 shell: the phase source and the status lines keep a one-minute floor, the alerts the push-safety period', () => {
    at(NIGHT);
    expect(periodOf('sessionMode', undefined)).toBe(60_000);
    expect(periodOf('kiteStatus', undefined)).toBe(60_000);
    expect(periodOf('shellHealth', undefined)).toBe(60_000);
    expect(periodOf('shellStream', undefined)).toBe(OFF_MARKET_POLL_MS);
    expect(periodOf('monitor', undefined)).toBe(120_000);   // T-2592: the tab's one /monitor read
    expect(alertsPollMs(false)).toBe(120_000);   // a hidden tab with the stream down polled every 15 s all night
    expect(alertsPollMs(false, LIVE)).toBe(ALERTS_POLL_MS);
    at(LIVE);
    for (const name of ['sessionMode', 'kiteStatus', 'shellHealth', 'shellStream', 'monitor']) expect(periodOf(name, undefined)).toBe(15_000);
  });

  it('#10 market reads (Insight, Dashboard, Charts, Desk) slow off-market; other live reads keep their period', () => {
    const oi = INSIGHT_QUERIES.oi('NIFTY');
    const market = liveQueryOptions({key: ['x'], queryFn: async () => 1, intervalMs: 10_000, market: true});
    const other = liveQueryOptions({key: ['y'], queryFn: async () => 1, intervalMs: 30_000});
    at(LIVE);
    expect(oi.refetchInterval()).toBe(15_000);
    expect(market.refetchInterval()).toBe(10_000);
    at(NIGHT);
    expect(oi.refetchInterval()).toBe(OFF_MARKET_POLL_MS);
    expect(market.refetchInterval()).toBe(OFF_MARKET_POLL_MS);
    expect(other.refetchInterval()).toBe(30_000);
    expect(INSIGHT_QUERIES.smartOiDates('NIFTY').refetchInterval).toBe(false);   // a read-once stays read-once
  });

  it('the test-mode gate and the journal Kite-today read are market polls (old: 60 s and 30 s all night)', () => {
    const testMode = liveQueryOptions(testModeRead());
    const journal = liveQueryOptions(kiteTodayRead(async () => ({ok: true, json: async () => ({})})));
    at(LIVE);
    expect(testMode.refetchInterval()).toBe(60_000);
    expect(journal.refetchInterval()).toBe(30_000);
    at(NIGHT);
    expect(testMode.refetchInterval()).toBe(OFF_MARKET_POLL_MS);
    expect(journal.refetchInterval()).toBe(OFF_MARKET_POLL_MS);
  });
});

describe('web date rules from the served schedule (G10 #3, #4)', () => {
  const days = schedule.session_days.days;
  it('Day replay offers the previous session in IST (old: the UTC date of now - 24 h with a weekday skip)', () => {
    expect(REVIEW.replayDefaultDate(Date.parse('2026-10-13T02:00:00+05:30'), days)).toBe('2026-10-12');   // Tue 02:00 IST (old: Fri 9 Oct)
    expect(REVIEW.replayDefaultDate(Date.parse('2026-10-21T10:00:00+05:30'), days)).toBe('2026-10-19');   // Tue 20 Oct holiday skipped
    expect(REVIEW.replayDefaultDate(Date.parse('2026-11-09T10:00:00+05:30'), days)).toBe('2026-11-08');   // the Muhurat session
    expect(REVIEW.replayDefaultDate(Date.parse('2026-10-13T10:00:00+05:30'), null)).toBe('');
  });

  it('the OI timeline axis is the day\'s trading window: Muhurat 14:20-15:40, a normal day from 09:15', () => {
    const pt = (day, time) => ({timestamp: `${day}T${time}:00+05:30`, time});
    const muhurat = timelineWindow(schedule, [pt('2026-11-08', '14:25'), pt('2026-11-08', '15:39')]);
    expect(muhurat).toEqual({start: 14 * 60 + 20, end: 15 * 60 + 40});
    expect(timelineTicks(muhurat)).toEqual([14 * 60 + 20, 15 * 60, 15 * 60 + 40]);
    expect(timelineWindow(schedule, [pt('2026-10-23', '10:00')]).start).toBe(9 * 60 + 15);
    expect(timelineWindow(null, [pt('2026-10-23', '10:00'), pt('2026-10-23', '11:00')])).toEqual({start: 600, end: 660});   // unread: the points' span
  });
});
