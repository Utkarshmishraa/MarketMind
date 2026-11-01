// T-2507 wave 1: the shared modules that replaced the duplicate computations of the 31 Oct audit (M1-M14). Behaviour
// only, on SIMULATED bodies with a fixed clock; each case failed on the old code (a copy gave another answer, or the
// shared function did not exist).
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {exactMoney, fixed, moveText, percentOf, roundHalfUp, signedNumber} from '../lib/ui-core/money.js';
import {addDays, dayLabel, expiryWords, sessionStep, squareOffOf, tradingSessions} from '../lib/market-calendar.js';
import {closingAuctionNote, phaseOf} from '../lib/session-phase.js';
import * as kiteWords from '../lib/kite-state.js';
import {kiteItem} from '../lib/readiness.js';
import {servedReadiness} from './support/served-readiness.js';
import {accountCash} from '../lib/account-cash.js';
import {monitorSymbols, storiesAbout, storySymbols} from '../lib/story-match.js';
import {banListState} from '../lib/ban-list.js';
import {candleSession} from '../lib/market-day.js';
import {chainWalls, wallsSummary} from '../lib/option-context.js';
import {dayNetView} from '../lib/personal-trades.js';
import {kiteChip} from '../components/shell/market-panel.js';
import {kiteTabView} from '../components/settings/model.js';

const require = createRequire(import.meta.url);
const review = require('../lib/desk-logic/desk-review.js');
const levels = require('../lib/position-levels.js');
const IST = (d, t) => Date.parse(`${d}T${t}+05:30`);

describe('M5 one number format: half up and binary-safe, the true minus sign', () => {
  it('rounds 262.725 up (toFixed and Intl give 262.72) and signs with U+2212', () => {
    expect(roundHalfUp(262.725, 2)).toBe(262.73);
    expect(fixed(262.725)).toBe('262.73');
    expect(signedNumber(-3.2, 2, ' R')).toBe('−3.20 R');
    expect(signedNumber(1.005, 2)).toBe('+1.01');
    expect(signedNumber(-0.001, 2)).toBe('0.00');   // a loss that rounds to nothing has no sign
    expect(exactMoney(-625, {sign: true})).toBe('−₹625.00');
    expect(moveText(-1.1)).toBe('▼ −1.10%');
    expect(percentOf(0.523)).toBe('52%');
    expect(fixed(null)).toBe('—');
  });
  it('Desk Review uses them: the actual R of an exit rounds half up with the true minus sign', () => {
    const lines = review.outcomeExitLines({exit_reason: 'T1', r_multiple: 1.005, net_rupees_1_lot: -625.4});
    expect(lines[0].v).toBe('T1 · +1.01 R · ₹ −625 after costs');
  });
});

describe('M3 one calendar of exchange days', () => {
  const days = {'2026-11-06': 'OPEN', '2026-11-07': 'WEEKEND', '2026-11-08': 'OPEN', '2026-11-09': 'OPEN', '2026-11-10': 'HOLIDAY',
    '2026-11-11': 'SPECIAL_PENDING'};
  it('counts sessions both ends included; an unsettled day is unknown, never zero', () => {
    expect(tradingSessions('2026-11-06', '2026-11-09', days)).toBe(3);   // Muhurat Sunday counts
    expect(tradingSessions('2026-11-09', '2026-11-11', days)).toBeNull();   // the old Options copy counted it as 0
    expect(tradingSessions('2026-11-09', '2026-11-12', days)).toBeNull();
  });
  it('steps to the next session and names the first day it cannot settle', () => {
    expect(sessionStep(days, '2026-11-06', 1)).toEqual({day: '2026-11-08', missing: null});
    expect(sessionStep(days, '2026-11-09', 1)).toEqual({day: null, missing: '2026-11-11'});
  });
  it('one day label, no leading zero (as lib/ist-format.js istDateWeekday)', () => {
    expect(dayLabel('2026-10-08')).toBe('Thu 8 Oct');
    expect(dayLabel('not a day')).toBe('');
    expect(addDays('2026-10-31', 1)).toBe('2026-11-01');
  });
});

describe('M2 / M4 one session reader and one closing-auction note', () => {
  it('phaseOf fails soft without a served schedule (no clock rule of its own)', () => {
    expect(phaseOf(null, IST('2026-10-08', '10:00:00'))).toBeNull();
    expect(phaseOf({rules: {}}, IST('2026-10-08', '10:00:00'))).toBeNull();
  });
  it('the note takes its window from the served schedule, in minutes or HH:MM, and is empty while not frozen', () => {
    const a = closingAuctionNote({frozen: true, window: [915, 935], closeAfter: 935, optionsTo: 940});
    const b = closingAuctionNote({frozen: true, window: ['15:15', '15:35'], closeAfter: '15:35', optionsTo: '15:40'});
    expect(a).toEqual(b);
    expect(a.text).toBe('Closing auction 15:15–15:35: index and stock prices are frozen, not live. Official close after 15:35. Options trade to 15:40.');
    expect(closingAuctionNote({frozen: false, window: ['15:15', '15:35']})).toEqual({frozen: false, since: '15:15', text: ''});
  });
});

describe('M1 / T-2514 one Kite state behind the header, Health and Kite and accounts: the server kite item', () => {
  const now = IST('2026-10-08', '10:00:00');
  const header = kite => ({header: {readiness: servedReadiness({kite})}});
  it('the web keeps only the Kite words: no Kite state of its own', () => {
    expect(kiteWords.kiteValidUntil(IST('2026-10-08', '05:00:00'))).toBe('06:00 today');
    expect(kiteWords.kiteValidUntil(now)).toBe('06:00 tomorrow');
    expect(Object.keys(kiteWords).sort()).toEqual(['KITE_TOKEN', 'kiteValidUntil']);   // old code: + kiteState
  });
  it('every page says the same state for one served item', () => {
    const expired = {state: 'expired', level: 'act', words: 'Kite login needed: the token has expired'};
    expect(kiteChip({operations: header(expired)}, now, {id: 'SESSION'})).toMatchObject({text: 'Kite logged out', loggedOut: true});
    expect(kiteTabView({item: kiteItem(header(expired).header), phase: {id: 'SESSION'}, now}).code).toBe('ENDED_IN_SESSION');
    const ok = {state: 'connected'};
    expect(kiteChip({operations: header(ok)}, now, {id: 'SESSION'}).text).toBe('Kite OK until 06:00');
    expect(kiteTabView({item: kiteItem(header(ok).header), phase: {id: 'SESSION'}, now}).code).toBe('CONNECTED');
    const dev = {state: 'dev', machine: 'dev', words: 'Dev PC: no Kite login, by design'};
    expect(kiteChip({operations: header(dev)}, now, null).text).toBe('dev PC: no Kite');
    expect(kiteTabView({item: kiteItem(header(dev).header), now}).code).toBe('DEV_PC');
    // the broker body only adds the Kite tab's details: no key saved, the login time
    expect(kiteTabView({item: kiteItem(header({state: 'unconfigured', level: 'act'}).header), status: {hasApiKey: false}, now}).code)
      .toBe('NOT_CONFIGURED');
  });
});

describe('M14 one account cash reader', () => {
  it('reads the risk budget and the risk-day account block alike', () => {
    const budget = {live_cash: null, capital: {live_cash: 41250, live_cash_as_of: '2026-10-08T04:00:00Z', base: 50000, as_of: '2026-10-08T03:46:00Z', opening_balance: 52000}};
    expect(accountCash(budget)).toMatchObject({cash: 41250, cashAsOf: '2026-10-08T04:00:00Z', base: 50000, baseAsOf: '2026-10-08T03:46:00Z', openingBalance: 52000});
    expect(accountCash({live_cash: '41250', live_cash_as_of: 'X'})).toMatchObject({cash: 41250, cashAsOf: 'X'});
    expect(accountCash({unavailable: 'Kite margins not read'})).toMatchObject({cash: null, cashReason: 'Kite margins not read'});
    expect(accountCash({unavailable: {live_cash: 'no login'}}).cashReason).toBe('no login');
    expect(accountCash(null)).toMatchObject({read: false, cash: null});
  });
});

describe('M10 one story-to-symbol matcher', () => {
  it('matches mapped stories and raw feed items the same way', () => {
    const raw = {title: 'a', tickers: ['tcs', {symbol: 'INFY'}, {ticker: 'bad symbol!'}]};
    const mapped = {title: 'b', symbols: ['TCS']};
    expect(storySymbols(raw)).toEqual(['TCS', 'INFY']);
    const by = storiesAbout([raw, mapped], ['TCS']);
    expect([...by.keys()]).toEqual(['TCS']);
    expect(by.get('TCS')).toEqual([raw, mapped]);
    expect(monitorSymbols({active: [{tradingsymbol: 'NIFTY26N0425000CE'}], queue: {items: [{symbol: 'tcs'}]}})).toEqual(['NIFTY', 'TCS']);
  });
});

describe('M12 one ban-list state', () => {
  it('says unread, not reported, no session, loaded or missing', () => {
    expect(banListState(null).state).toBe('unread');
    expect(banListState({}).state).toBe('not-reported');
    expect(banListState({ban_list: {trading_day: false}}).state).toBe('no-session');
    expect(banListState({ban_list: {trading_day: true, loaded: true}}).state).toBe('loaded');
    expect(banListState({ban_list: {session: '2026-10-08', trading_day: true, loaded: false}})).toMatchObject({state: 'missing', hint: expect.stringContaining('2026-10-08')});
  });
});

describe('M13 one candle-session summary for the Charts KPI strip and card', () => {
  it('summarises the last IST day of closed candles; an index has no volume', () => {
    const t = s => Math.floor(Date.parse(s) / 1000);
    const closed = [{time: t('2026-10-07T09:55:00Z'), open: 90, high: 95, low: 88, close: 94, volume: 5},
      {time: t('2026-10-08T03:45:00Z'), open: 100, high: 105, low: 99, close: 103, volume: 10},
      {time: t('2026-10-08T03:50:00Z'), open: 103, high: 104, low: 101, close: 102, volume: 20}];
    expect(candleSession(closed)).toMatchObject({open: 100, high: 105, low: 99, close: 102, range: 6, candles: 2, volume: 30});
    expect(candleSession(closed, {indexSeries: true}).volume).toBeNull();
    expect(candleSession([])).toBeNull();
  });
});

describe('M9 one walls reader', () => {
  it('reads both sides once; the summary adds the distance only while the spot is not frozen', () => {
    const body = {walls: {support_strike: 24900, support_oi: '120', support_strength: 'CLEAR', resistance_strike: 25200, resistance_strength: 'WEAK', wall_range_pts: 300}};
    expect(chainWalls(body)).toMatchObject({put: {strike: 24900, oi: 120, weak: false}, call: {strike: 25200, weak: true}, rangePts: 300});
    expect(chainWalls({}).put).toBeNull();
    expect(wallsSummary(body, {spot: 25000}).call.distance).toBe(200);
    expect(wallsSummary(body, {spot: 25000, frozen: true}).call.distance).toBeNull();
  });
});

describe('M6 / M7 one day block and one levels reader', () => {
  it('dayNetView carries the Tracker day block counts (the Dashboard no longer recounts wins from rows)', () => {
    expect(dayNetView({wins: 2, losses: 1, trades: 3, unrealised: -40, day_net: {value: 10}})).toMatchObject({wins: 2, losses: 1, trades: 3, unrealised: -40});
    expect(dayNetView(null)).toMatchObject({wins: null, trades: null});
  });
  it('positionLevels reads the stop in force and keeps your GTT for reference', () => {
    const r = {side: 'BUY', level_sources: {in_force: {stop: 95, source: 'USER_PLAN'}, mia: {stop: 92, targets: [125]}, yours: {gtt_stop: 85}}};
    expect(levels.positionLevels(r)).toMatchObject({stop: 95, source: 'USER_PLAN', targets: [125], yoursText: 'your GTT SL 85.00', unavailable: false});
    expect(levels.positionLevels({}).unavailable).toBe(true);
  });
});

// T-2507 step 0: days to expiry in words and the square-off time, shared by the Desk and Trades (each had its own or none).
describe('expiry words and square-off time (market-calendar)', () => {
  it('says today, tomorrow, N sessions, or the date when the count is not known', () => {
    expect(expiryWords({known: true, isExpiryDay: true, sessionsLeft: 1})).toBe('Expires today');
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: 2})).toBe('Expires tomorrow');
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: 4})).toBe('Expires in 3 sessions');
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: null, label: 'Tue 3 Nov'})).toBe('Expires Tue 3 Nov');
    expect(expiryWords({known: false})).toBe(null);
  });
  it('counts only the sessions after today, and says tomorrow only for tomorrow\'s date (owner 1 Nov)', () => {
    // Sun 1 Nov, expiry Tue 3 Nov: Mon and Tue are both ahead (old code: "Expires tomorrow")
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: 2, todayOpen: false, calendarDaysLeft: 2, label: 'Tue 3 Nov'}))
      .toBe('Expires in 2 sessions · Tue 3 Nov');
    // Fri, expiry Mon: the next session, but not tomorrow's date
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: 2, todayOpen: true, calendarDaysLeft: 3, label: 'Mon 2 Nov'}))
      .toBe('Expires next session · Mon 2 Nov');
    // Mon, expiry Tue
    expect(expiryWords({known: true, isExpiryDay: false, sessionsLeft: 2, todayOpen: true, calendarDaysLeft: 1, label: 'Tue 3 Nov'}))
      .toBe('Expires tomorrow · Tue 3 Nov');
  });
  it("uses the served regular-day time, and on a special session only the day's own cited time", () => {
    const regular = {facts: {misFo: '15:20'}, schedule: {session_days: {special: {}}}};
    expect(squareOffOf(regular, '2026-11-02', 'OPTION')).toEqual({time: '15:20', special: null});
    expect(squareOffOf({facts: {}}, '2026-11-02', 'OPTION').time).toBe(null);
    const muhurat = {name: 'Muhurat'};
    const cited = {schedule: {session_days: {special: {'2026-11-08': muhurat}}}, facts: {misFo: '15:20', misToday: {
      day: '2026-11-08', special: true, fo: '19:05', cas_stocks: '19:00', non_cas_stocks: '18:55', evidence: [{title: 'Zerodha notice'}]}}};
    expect(squareOffOf(cited, '2026-11-08', 'FUTURE')).toMatchObject({time: '19:05', special: muhurat});
    expect(squareOffOf(cited, '2026-11-08', 'EQUITY')).toMatchObject({time: null});        // stock times disagree
    const unpublished = {schedule: cited.schedule, facts: {misFo: '15:20'}};
    expect(squareOffOf(unpublished, '2026-11-08', 'OPTION')).toMatchObject({time: null, special: muhurat});   // never the regular time
  });
});
