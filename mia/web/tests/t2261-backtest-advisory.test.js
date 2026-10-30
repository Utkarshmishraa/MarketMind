// T-2261 (owner 29 Oct 2026 ~16:30 IST, docs/DECISIONS.md D-011: "flip the switch today", ALL FAMILIES): the backtest
// gate is advisory. Ready to take is still the server's TAKE verdict alone (orchestrator/ideas/desk_action.py); a card
// whose backtest loses lands there when every other check passes, and every card shows the server's backtest line as
// advice: amber when it loses or has no figure, green when it makes money after costs. Fails on the old code: the row
// had no backtest field and the card showed no advisory line. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-30T05:00:00Z');   // 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, min, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(min),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26OCT${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]},
    backtest_gate: {verdict: 'HOLD', expectancy: -186, n: 604, t1_rate: 0.58, break_even_t1_rate: 0.64}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const LOSES = 'Backtest (managed exit): loses ₹186 / lot after costs (604 past trades, T1 58% vs 64% needed) — advisory, not a block';
const TAKE_LOSING = card('T1', 4, {desk_action: 'TAKE', why_take: 'Risk checks pass · Liquid (spread 0.33 %) · Entry reached (122.40 ≥ 121.68) · Inside the entry window',
  risk_1_lot: {rupees: 2380, text: 'Risk 1 lot: ₹2,380 (costs and slippage in)'}, ready_since: at(2), backtest_advisory: {text: LOSES, tone: 'warn'}});
const TAKE_GOOD = card('T2', 3, {desk_action: 'TAKE', why_take: 'Risk checks pass · Liquid · Entry reached · Inside the entry window',
  backtest_advisory: {text: 'Backtest: makes +₹420 / lot after costs — advisory', tone: 'good'}});
const BLOCKED = card('B1', 2, {risk_gate: {verdict: 'BLOCK', reasons: ['premium chase 14% above 10%'], checks: []}, desk_action: 'WATCH',
  watch_reason: 'Risk check fails: premium chase 14% above 10%', backtest_advisory: {text: LOSES, tone: 'warn'}});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [TAKE_LOSING, TAKE_GOOD], blocked: [BLOCKED], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const lane = id => desk.lanes.find(l => l.id === id);

describe('T-2261 Ready to take ignores the backtest; the risk gate still keeps a card out', () => {
  it('a losing-backtest card the server judged TAKE is Ready to take with a plain Approve', () => {
    expect(lane('decide').rows.map(r => r.ideaId).sort()).toEqual(['T1', 'T2']);
    const row = desk.byKey.get('q:E-T1');
    expect(row.approval.mode).toBe('approve');
    expect(row.chip.text).toBe('READY TO TAKE');
  });
  it('a card failing the risk gate stays Watch only with that reason, its backtest still shown', () => {
    expect(lane('watch').rows.map(r => r.ideaId)).toEqual(['B1']);
    const v = M.rowView(desk.byKey.get('q:E-B1'), null, false);
    expect(v.watch).toBe('Watch only — do not trade · Risk check fails: premium chase 14% above 10%');
    expect(v.backtest).toEqual({text: LOSES, tone: 'act'});
  });
});

describe('T-2261 the advisory wording', () => {
  it('a losing backtest on a Ready card: plain words, amber, "advisory, not a block"', () => {
    const v = M.rowView(desk.byKey.get('q:E-T1'), null, false);
    expect(v.backtest).toEqual({text: LOSES, tone: 'act'});
    expect(v.backtest.text).not.toMatch(/[A-Z]{3,}_[A-Z]/);   // no internal codes on screen
    expect(v.take.why).not.toMatch(/Backtest/);              // the backtest is advice, not one of the passing checks
  });
  it('a positive backtest is green', () => {
    expect(M.rowView(desk.byKey.get('q:E-T2'), null, false).backtest).toEqual({text: 'Backtest: makes +₹420 / lot after costs — advisory', tone: 'ok'});
  });
  it('a card without the server line shows none (nothing is invented in the browser)', () => {
    const bare = M.buildDesk({...src, monitor: {...src.monitor, queue: {items: [card('N1', 1, {desk_action: 'WATCH', watch_reason: 'Entry not triggered: wait for 121.68'})]}}}, {now: NOW});
    expect(M.rowView(bare.byKey.get('q:E-N1'), null, false).backtest).toBeNull();
  });
});
