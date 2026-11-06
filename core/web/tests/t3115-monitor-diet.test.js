// T-3115: /monitor over its budgets after every open idea alert joined the feed. An idea's feed row now carries only what a
// reader uses and a gate check's label and unit are sent once (body.shared.checks).
// Fails on the old reader: a check without its words. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {alertBox} from '../components/alerts-global/alert-box';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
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
  it('the row classifies, ranks and groups as before: fired at its event time, counted once', () => {
    const [e] = fx.classify({now: NOW, alerts: [row()], active: [], day: fx.istDayOf(NOW)});
    expect(e).toMatchObject({id: 'k1', firedAt: Date.parse(FIRED), rank: 0.5, direction: 'bullish', verified: false,
      symbol: 'S126NOV100CE', detail: 'Not verified: entry not reached'});
    const [g] = M.groupAlerts([row()], 300);
    expect(g).toMatchObject({id: 'k1', tier: 'action', count: 1});
    expect(M.groupAlerts([row({reports: 3})], 300)[0].count).toBe(3);
    expect(M.serviceAlertText(row())).toBeNull();                                   // an idea kind never read alert_detail
  });
});

describe('T-3115 a gate check\'s words sent once', () => {
  const words = {bid_ask_spread: {label: 'Bid-ask spread', unit: 'percent'}};
  const shared = {rule: 'x', facts: {}, events: {}, checks: words};
  const card = checks => ({event_id: 'E1', risk_gate: {verdict: 'BLOCK', checks}});
  const base = {name: 'bid_ask_spread', status: 'FAIL', value: 3, limit: 2};
  const join = checks => M.joinSharedFacts({shared, queue: {items: [card(checks)]}}).queue.items[0].risk_gate.checks[0];

  it('a check without its words reads them; its own value and a null win', () => {
    expect(join([base])).toEqual({...base, ...words.bid_ask_spread});               // old: no label, no unit
    expect(join([{...base, label: 'Own'}]).label).toBe('Own');
    expect(join([{...base, unit: null}]).unit).toBeNull();
  });
  it('a check the table does not name and a body without the table stay as they are', () => {
    const other = {name: 'other', status: 'PASS'};
    expect(join([other])).toEqual(other);
    const old = {shared: {rule: 'x', facts: {}, events: {}}, queue: {items: [card([base])]}};
    expect(M.joinSharedFacts(old).queue.items[0].risk_gate.checks[0]).toEqual(base);
  });
});
