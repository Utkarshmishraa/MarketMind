// T-1184 (owner 24 Oct 2026, spec 7.1 / 7.3): approving an idea means "MarketMind monitors this alert", never "you bought
// it"; the alerts about your own positions are listed on Personal Trades with the Desk's own rule. Old code: the approved
// row said "TRACKED · BUY NOW · approved 11:10" and the button "Track this trade ... from your buy to its exit"; Personal
// Trades listed no alert. SIMULATED data, fixed clock.
import {describe, expect, it} from 'vitest';
import {createRequire} from 'node:module';
import {tradeAlertLines, TRADE_ALERTS_MAX} from '../lib/alert-view.js';   // T-2592: moved from components/personal/trade-alerts.js
import {kiteDisplayName} from '../lib/personal-trades.js';
import {plainLabel} from '../lib/ui-core/plain-words.js';
// the Trades page's own name and word formats (components/personal/PersonalTrades.jsx TRADE_ALERT_WORDS)
const WORDS = {nameOf: tradingsymbol => kiteDisplayName({tradingsymbol}), wordOf: plainLabel};

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const R = require('../lib/personal-alert.js');
const NOW = Date.parse('2026-10-26T06:00:00Z');   // 11:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();

describe('approval reads Monitoring on the Desk', () => {
  const src = {session: {mode: 'LIVE', calendar_verified: true}, monitor: {config: {}, active: [], queue: {items: []}, alerts: [],
    waiting: [{key: 'w1', idea_id: 'i1', tradingsymbol: 'NIFTY26O2725300CE', approved_at: at(20), lapse_at: new Date(NOW + 1800000).toISOString(),
      idea: {name: 'SIMULATED NIFTY 25300 CE', entry: 90, stop: 70}}]}};
  it('the approved row says MONITORING and "monitoring since", never "BUY NOW"', () => {
    const row = M.buildDesk(src, {now: NOW}).byKey.get('wait:w1');
    expect(row.chip.text).toBe('MONITORING');
    expect(row.sub).toMatch(/monitoring since 11:10/);
    expect(JSON.stringify(row)).not.toMatch(/BUY NOW|your buy/i);
  });
  it('the approve button is "Monitor this idea" and says it is no order and not your trade', () => {
    const item = {event_id: 'E1', status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(2),
      payload: {symbol: 'NIFTY', event_type: 'NEW_IDEA', price: 100, idea_id: 'i2', contract: {tradingsymbol: 'NIFTY26O2725200CE', option_type: 'CE', lot_size: 65},
        detail: {stop: 80, targets: [130]}}, risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'TAKE'};   // T-2111: only a TAKE card is approvable
    const s = {...src, monitor: {...src.monitor, waiting: [], queue: {items: [item]}}};
    const desk = M.buildDesk(s, {now: NOW});
    const row = desk.rows.find(r => r.kind === 'idea');
    const decision = M.caseSteps(row, s, {now: NOW}).find(x => x.id === 'decision');
    const approve = decision.actions.find(a => a.id === 'approve');
    expect(approve.label).toBe('Monitor this idea');
    expect(approve.title).toMatch(/monitors this alert/);
    expect(approve.title).toMatch(/no order is placed, it is not a trade of yours and the gates still apply/);
    expect(JSON.stringify(decision)).not.toMatch(/Track this trade|your buy/);
  });
});

describe('Personal Trades: alerts on your trades today', () => {
  const feed = alerts => ({data: {view: 'alerts', alerts}, error: ''});
  it('lists only alerts about your positions, today, newest first, in words', () => {
    const v = tradeAlertLines(feed([
      {event_id: 'a1', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'P1', name: 'NIFTY 24500 CE', event_at: at(30)},
      {event_id: 'a2', event_type: 'TARGET_1_HIT', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'P2', tradingsymbol: 'BANKNIFTY26OCT56500CE', event_at: at(5)},
      {event_id: 'a3', event_type: 'NEW_IDEA', tier: 'action', category: 'OPTION_IDEA', name: 'MIA idea', event_at: at(1)},   // a system alert: Desk only
      {event_id: 'a4', event_type: 'STOP_HIT', tier: 'critical', category: 'PERSONAL_TRADE', position_id: 'P3', event_at: '2026-10-23T05:00:00Z'},   // an earlier day
    ]), NOW, WORDS);
    expect(v.state).toBe('ok');
    expect(v.rows.map(r => [r.id, r.time, r.name, r.tone])).toEqual([
      ['a2', '11:25', 'BANKNIFTY OCT 56500 CE', 'act'], ['a1', '11:00', 'NIFTY 24500 CE', 'crit']]);
    expect(v.rows[1].what).toMatch(/^Stop/);
  });
  it('formats a compact contract supplied as the alert name, preserving readable names', () => {
    const v = tradeAlertLines(feed([
      {event_id: 'raw', category: 'PERSONAL_TRADE', name: 'HDFCBANK26NOV680PE', event_at: at(1)},
      {event_id: 'named', category: 'PERSONAL_TRADE', name: 'HDFCBANK NOV 680 PE (SIMULATED)', event_at: at(2)},
    ]), NOW, WORDS);
    expect(v.rows.map(r => r.name)).toEqual(['HDFCBANK NOV 680 PE', 'HDFCBANK NOV 680 PE (SIMULATED)']);
  });
  // batch 2 review #7: category TRADE also carries the Orchestrator's own decision deliveries (orchestrator/api.py
  // deliver_outbox, source ORCHESTRATOR) and approved-idea monitoring events; old code counted every TRADE row as yours
  it('a TRADE row about an MIA idea is not your trade; one naming your position or held idea is', () => {
    const v = tradeAlertLines(feed([
      {event_id: 'd1', event_type: 'APPROVED', tier: 'info', category: 'TRADE', idea_id: 'i9', name: 'MIA idea NIFTY 25300 CE', event_at: at(3)},
      {event_id: 't1', event_type: 'STOP_NEAR', tier: 'action', category: 'TRADE', position_id: 'P7', name: 'NIFTY 24600 PE', event_at: at(4)},
      {event_id: 'h1', event_type: 'TIME_EXIT', tier: 'action', category: 'TRADE', idea_id: 'i8', held_link_id: 'L1', name: 'NIFTY 24700 CE', event_at: at(6)},
    ]), NOW, WORDS);
    expect(v.rows.map(r => r.id)).toEqual(['t1', 'h1']);
    expect(R.isPersonalAlert({latest: {category: 'TRADE', idea_id: 'i9'}})).toBe(false);
    expect(R.isPersonalAlert({latest: {category: 'PERSONAL_TRADE'}})).toBe(true);
  });
  it('never reads "no alert" from a missing or failed feed, and caps the list', () => {
    expect(tradeAlertLines({data: null, error: ''}, NOW).state).toBe('loading');
    expect(tradeAlertLines({data: null, error: 'HTTP 503'}, NOW)).toMatchObject({state: 'unavailable', reason: 'HTTP 503'});
    const many = Array.from({length: TRADE_ALERTS_MAX + 3}, (_, i) => ({event_id: `m${i}`, event_type: 'STOP_NEAR', tier: 'action', category: 'PERSONAL_TRADE', position_id: 'P', event_at: at(i)}));
    expect(tradeAlertLines(feed(many), NOW, WORDS)).toMatchObject({more: 3});
  });
});
