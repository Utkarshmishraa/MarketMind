// T-3115: /monitor over its budgets after every open idea alert joined the feed. An idea's feed row now carries only what a
// reader uses and a gate check's label and unit are sent once (body.shared.checks).
// Fails on the old reader: a check without its words. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';

const require = createRequire(import.meta.url);
const fx = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-11-06T05:00:00Z');   // 10:30 IST
const FIRED = new Date(NOW - 60000).toISOString();
// the server's idea row (alerts/feed.py IDEA_ROW_KEYS): no fired_at, status, kind, title, category, alert_detail, reports of 1
const row = (over = {}) => ({event_id: 'e1', event_type: 'IDEA', event_at: FIRED,
  symbol: 'S1', idea_id: 'i1', tradingsymbol: 'S126NOV100CE', alert_key: 'k1', tier: 'action', direction: 'bullish', rank: 0.5,
  verification: {ready: false, text: 'Not verified: entry not reached'}, ...over});
const body = (alerts = [row()]) => ({alerts, active: [], alerts_derived: [], queue: {items: []},
  alerts_policy: {enabled: false}, alert_stats: {flood: false}});

describe('T-3115 an idea alert row without the stored copy', () => {
  it('the rail takes the card from the alert and an idea with no card has no levels', () => {
    const card = {event_id: 'card-7', payload: {event_type: 'IDEA', price: 10, detail: {stop: 8}}};
    expect(alertBox({monitor: body([row({card})]), now: NOW}).items[0].focus).toBe('card-7');
    expect(alertBox({monitor: body(), now: NOW}).items[0].levels).toBe('');
  });
});

