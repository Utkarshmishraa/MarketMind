// T-2847 (live check 5 Nov): the Desk's "Alerts today" tile read "Not available" with the Why "GET /monitor has no
// notification summary" while the bell showed 10 alerts; before the open it and "Favoured side" were a bare "Not
// available" (T-2541 follow-up). Root cause: the tile counted a second record (the notify summary of entry ideas,
// monitor.silenced: null until an idea of the day reached the inbox, and 207 "alerted" ideas mid-session against the
// bell's 10), and its reason was a fixed text shown even beside a value. Now it counts the bell's own alert record
// (monitor.alert_stats, lib/alert-view.js alertsToday: the tiers that need you), and before the open both tiles say why
// and when they fill in (the served schedule's F&O open). Fixed clock, SIMULATED bodies; fails on the old code.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertsToday} from '../lib/alert-view.js';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const ist = hm => Date.parse(`2026-11-05T${hm}:00+05:30`);
const SCHEDULE = {verified: true, new_alerts_allowed: true, segments: {FO: {continuous: ['09:15', '15:40']}, INDEX: {continuous: ['09:15', '15:15']}}};
const session = (mode, over = {}) => ({mode, label: mode, trading_day: true, calendar_verified: true, opens_in_seconds: null, closes_in_seconds: null, schedule: SCHEDULE, ...over});
const STATS = {day: '2026-11-05', total: 41, by_tier: {critical: 1, action: 10, info: 30}, groups_by_tier: {critical: 1, action: 9, info: 30}, count_tiers: ['action', 'critical']};
const ZERO = {day: '2026-11-05', total: 0, by_tier: {critical: 0, action: 0, info: 0}, groups_by_tier: {critical: 0, action: 0, info: 0}, count_tiers: ['action', 'critical']};
// the notify summary of entry ideas: 207 reached the inbox (the old tile's count)
const SILENCED = {by_segment: {FNO: {shown: 195, silenced: 0, by_reason: {}}, STOCK: {shown: 12, silenced: 0, by_reason: {}}}};
const monitor = over => ({config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}, ...over});

function kpis(mon, sess, now, watch) {
  const src = {monitor: mon, session: sess, limits: {}};
  const desk = M.buildDesk(M.srcBundle(src), {now});
  const k = M.deskKpiFacts(desk, {monitor: mon, session: sess, watch, at: {monitor: now, watch: watch ? now : undefined}, err: {}}, now);
  return {alerts: k.find(x => x.id === 'alerts'), nifty: k.find(x => x.id === 'nifty'), day: M.deskDayLine(desk, mon)};
}

describe('Alerts today counts the bell\'s alert record', () => {
  it('alertsToday: the needs-you tiers as the bell groups them, information apart; unknown is null', () => {
    expect(alertsToday(STATS)).toEqual({day: '2026-11-05', needYou: 10, critical: 1, info: 30});
    expect(alertsToday(null)).toBeNull();
    expect(alertsToday({day: 'x'})).toBeNull();
  });
  it('in session: 10 alerts (not the 207 notified ideas), information alerts beside it, no "no summary" reason', () => {
    const {alerts, day} = kpis(monitor({alert_stats: STATS, silenced: SILENCED}), session('LIVE'), ist('11:50'));
    expect([alerts.value, alerts.unit, alerts.change, alerts.reason]).toEqual(['10', 'alerts', '30 information alerts (no sound)', '']);
    expect(alerts.source).toMatch(/same alert record as the bell/);
    expect(day.alerted).toBe(10);   // the drawer's day line says the same count
  });
  it('no idea notified yet today (no notify summary): still the bell\'s count, never "Not available"', () => {
    const {alerts} = kpis(monitor({alert_stats: STATS, silenced: null}), session('LIVE'), ist('09:40'));
    expect(alerts.value).toBe('10');
  });
  it('an answer without the alert record: unknown with a plain reason', () => {
    const {alerts} = kpis(monitor({}), session('LIVE'), ist('11:50'));
    expect(alerts.value).toBeNull();
    expect(alerts.reason).not.toMatch(/GET|summary/);
  });
});

describe('before the open both tiles say why and when they fill in (served schedule)', () => {
  const UNAVAILABLE = {bias: {state: 'UNAVAILABLE', side: null, reason: 'NO_CONTEXT_YET'}};
  it('pre-open 09:05: "None yet" until 09:15, "Not yet" until the first candle', () => {
    const {alerts, nifty} = kpis(monitor({alert_stats: ZERO, silenced: null}), session('PRE_OPEN', {opens_in_seconds: 600}), ist('09:05'), UNAVAILABLE);
    expect([alerts.value, alerts.reason]).toEqual(['None yet', 'Alerts start when the market opens at 09:15 IST (in 10 min).']);
    expect([nifty.value, nifty.loading]).toEqual(['Not yet', false]);
    expect(nifty.reason).toBe('Fills in after the first five-minute candle closes once the market opens at 09:15 IST (in 10 min).');
  });
  it('early morning on a trading day (closed, 08:30) reads the same way, even before the NIFTY read answers', () => {
    const {alerts, nifty} = kpis(monitor({alert_stats: ZERO}), session('CLOSED'), ist('08:30'));
    expect(alerts.value).toBe('None yet');
    expect(alerts.reason).toMatch(/opens at 09:15 IST \(in 45 min\)/);
    expect(nifty.value).toBe('Not yet');
  });
  it('after the close or on a holiday it is not "before the open"', () => {
    expect(kpis(monitor({alert_stats: ZERO}), session('CLOSED'), ist('16:30')).alerts.value).toBe('0');
    expect(kpis(monitor({alert_stats: ZERO}), session('HOLIDAY', {trading_day: false}), ist('08:30')).alerts.value).toBe('0');
  });
});
