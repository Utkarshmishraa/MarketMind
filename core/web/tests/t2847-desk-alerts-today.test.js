// T-2847 (live check 5 Nov): the Desk's "Alerts today" tile read "Not available" with the Why "GET /monitor has no
// notification summary" while the bell showed 10 alerts; before the open it and "Favoured side" were a bare "Not
// available" (T-2541 follow-up). Root cause: the tile counted a second record (the notify summary of entry ideas,
// monitor.silenced: null until an idea of the day reached the inbox, and 207 "alerted" ideas mid-session against the
// bell's 10), and its reason was a fixed text shown even beside a value. Now it counts the bell's own alert record
// (monitor.alert_stats, lib/alert-view.js alertsToday: the tiers that need you). T-3266: the old Desk's tiles are gone (the
// Desk's KPI line is core/ideas/desk_view_kpis.py); the shared count stays. SIMULATED bodies; fails on the old code.
import {describe, expect, it} from 'vitest';
import {alertsToday} from '../lib/alert-view.js';

const STATS = {day: '2026-11-05', total: 41, by_tier: {critical: 1, action: 10, info: 30}, groups_by_tier: {critical: 1, action: 9, info: 30}, count_tiers: ['action', 'critical']};

describe('Alerts today counts the bell\'s alert record', () => {
  it('alertsToday: the needs-you tiers as the bell groups them, information apart; unknown is null', () => {
    expect(alertsToday(STATS)).toEqual({day: '2026-11-05', needYou: 10, critical: 1, info: 30});
    expect(alertsToday(null)).toBeNull();
    expect(alertsToday({day: 'x'})).toBeNull();
  });
});
