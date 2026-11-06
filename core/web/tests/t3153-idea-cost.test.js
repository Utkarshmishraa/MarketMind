// T-3153 (owner 6 Nov 2026): an idea's measured round trip for one lot reaches its card and its alert in plain words, labelled
// measured with its sessions, and the cheapest measured classes (server rank) ring ahead of the rest and are not folded into the
// "more" notice while they are within the ring count. Fails on the old code: no cost words anywhere. Fixed clock, SIMULATED rows.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const FX = require('../lib/desk-logic/alerts-fx.js');
const {ideaCostText} = require('../lib/position-levels.js');

const NOW = Date.parse('2026-11-06T05:00:00Z');   // 10:30 IST
const WORDS = 'Round trip ₹412 for 1 lot, 18% of the gain to target 1 (measured, from Kite quotes, 14 sessions; charges in)';
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: new Date(NOW - 60000).toISOString(),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 110.55, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 81.1, targets: [132.35]}},
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: new Date(NOW).toISOString()},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'Not proven', ...over});

describe('T-3153 the round trip in words', () => {
  it('says rupees, share and that it is measured', () => {
    expect(ideaCostText([412, 18, 14])).toBe(WORDS);
  });
  it('says nothing when the server sent none or a broken one', () => {
    for (const bad of [undefined, null, [], [1, 2], ['a', 2, 3]]) expect(ideaCostText(bad)).toBe('');
  });
  it('reaches the card after its other lines; a test row shows none', () => {
    const items = [card('C1', {idea_cost: [412, 18, 14], idea_lines: ['Expiry Tue 17 Nov: 11 days left']}), card('T1', {idea_cost: [412, 18, 14], test: true})];
    const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
      monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items, blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
    const desk = M.buildDesk(src, {now: NOW});
    const view = id => M.rowView(desk.byKey.get(`q:E-${id}`), null, false);
    expect(view('C1').ideaLines).toEqual(['Expiry Tue 17 Nov: 11 days left', WORDS]);
    expect(view('T1').ideaLines).toEqual([]);
  });
  it('reaches the alert line after its verification', () => {
    const alert = {event_id: 'e1', alert_key: 'k1', event_type: 'IDEA', tier: 'action', symbol: 'NIFTY', idea_id: 'i1', tradingsymbol: 'NIFTY26N1724500CE', event_at: new Date(NOW - 5000).toISOString(),
      verification: {ready: false, text: 'Not verified: not proven'}, idea_cost: [412, 18, 14]};
    const [event] = FX.classify({alerts: [alert], active: [], now: NOW, day: FX.istDayOf(NOW)});
    expect(event.detail).toBe(`Not verified: not proven. ${WORDS}`);
  });
});

describe('T-3153 who rings first', () => {
  const effect = (id, rank, at) => ({id, everyEvent: true, firedAt: at, rank, isNew: true, sound: 'chime', visual: 'static', direction: 'bullish', period_ms: 1, count: 1});
  it('the two ranked ideas ring although they arrived last; the others share the notice', () => {
    const at = NOW - 1000;
    const stocks = [1, 2, 3].map(n => effect(`s${n}`, 0, at - n * 1000));
    const out = FX.applyFlow([...stocks, effect('nifty', 4, at), effect('bank', 4, at + 1)], {window_seconds: 300, rings_per_window: 2});
    const by = Object.fromEntries(out.map(e => [e.id, e.flow]));
    expect(by.nifty).toBeUndefined();
    expect(by.bank).toBeUndefined();
    expect(stocks.every(s => by[s.id] === 'grouped')).toBe(true);
  });
});
