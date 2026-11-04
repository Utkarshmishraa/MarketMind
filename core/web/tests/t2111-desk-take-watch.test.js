// T-2111 / T-2112 (owner 28 Oct 2026, docs/reviews/2026-10-28-ui-rethink.md A1-A4): the Desk has ONE action lane. Ready to
// take lists only the cards the server judged TAKE (orchestrator/ideas/desk_action.py), each with its Why take line, the
// risk for 1 lot and since when; every other card is Watch only ("Watch only — do not trade" and its one reason, no buy
// word, no Approve) with its paper result. Fails on the old code: every PENDING card was "Ready to take" with an Approve
// on arrival, held and thin cards sat in "Take with care" with an override Approve, and nothing carried a paper line.
// SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const FX = require('../lib/desk-logic/alerts-fx.js');

const NOW = Date.parse('2026-10-28T05:00:00Z');   // 10:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, min, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(min),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 121.68, idea_id: id,
    contract: {tradingsymbol: `SIMCO26OCT${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const TAKE = card('T1', 4, {desk_action: 'TAKE', why_take: 'Backtest +₹420/lot after costs · Risk checks pass · Liquid (spread 0.33 %) · Entry reached (122.40 ≥ 121.68) · Inside the entry window',
  risk_1_lot: {rupees: 2380, text: 'Risk 1 lot: ₹2,380 (costs and slippage in)'}, ready_since: at(2), ready_alert_key: 'rk-T1'});
const WAIT = card('W1', 1, {desk_action: 'WATCH', watch_reason: 'Entry not triggered: wait for 121.68',
  paper: 'Not triggered yet (paper) · entry 10.6 % away · stop 9.1 % passed · T1 36.4 % away'});
const HELD = card('H1', 6, {status: 'HELD_BACKTEST', desk_action: 'WATCH', watch_reason: 'Backtest loses: −₹380/lot after costs',
  paper: 'If bought at the trigger: +₹32 / lot (paper) · entry 0.6 % passed · stop 18.3 % away · T1 22.6 % away',
  payload: {...card('H1', 6).payload, backtest_hold: {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', figures: {expectancy: -380}}}});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [TAKE, WAIT], blocked: [], hard_to_exit: [], held: [HELD], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const lane = id => desk.lanes.find(l => l.id === id);

describe('T-2111 / T-2507 the lanes: Ready, Not takeable now, Done today (B2: no My trades lane)', () => {
  it('has exactly these three lanes; My trades, Take with care and Waiting for entry price are gone', () => {
    expect(desk.lanes.map(l => [l.id, l.title.split(' · ')[0]])).toEqual([['decide', 'Ready - verified'], ['watch', 'Being tested on paper'], ['done', 'Done today']]);
  });
  it('an idea you approved that waits for your entry is Not takeable now (no server TAKE verdict), never a trades lane', () => {
    const waiting = {key: 'w1', link_id: 'L1', idea_id: 'I-W', tradingsymbol: 'NIFTY26O2725300CE', approved_at: at(3), lapse_at: at(-30), idea: {name: 'SIM 25300 CE', entry: 90, stop: 70}};
    const d = M.buildDesk({...src, monitor: {...src.monitor, waiting: [waiting]}}, {now: NOW});
    expect(d.lanes.find(l => l.id === 'watch').rows.map(r => r.key)).toContain('wait:w1');
    expect(d.lanes.find(l => l.id === 'decide').rows.map(r => r.key)).not.toContain('wait:w1');
  });
  it('Ready to take holds only the server TAKE card; a new WATCH card and the held card are Watch only, newest first', () => {
    expect(lane('decide').rows.map(r => r.ideaId)).toEqual(['T1']);
    expect(lane('watch').rows.map(r => r.ideaId)).toEqual(['W1', 'H1']);
  });
  it('a card without a server verdict is Watch only (fails closed), never Ready to take', () => {
    const bare = M.buildDesk({...src, monitor: {...src.monitor, queue: {items: [card('N1', 1)]}}}, {now: NOW});
    expect(bare.lanes.find(l => l.id === 'decide').rows).toEqual([]);
    expect(bare.byKey.get('q:E-N1').approval.mode).toBe('none');
  });
});

describe('T-2111 the wording on each card', () => {
  it('a TAKE card: Why take, the risk for 1 lot, Ready since HH:MM and a plain Approve', () => {
    const row = desk.byKey.get('q:E-T1');
    const v = M.rowView(row, null, false);
    expect(v.take).toEqual({why: `Why verified: ${TAKE.why_take}`, risk: 'Risk 1 lot: ₹2,380 (costs and slippage in)', since: 'Ready since 10:28'});
    expect(v.watch).toBe('');
    expect(row.approval.mode).toBe('approve');
    expect(row.chip.text).toBe('READY TO TAKE');
  });
  it('a WATCH card: "Not takeable now" and its one reason, no buy word, no Approve', () => {
    for (const key of ['q:E-W1', 'q:E-H1']) {
      const row = desk.byKey.get(key);
      const v = M.rowView(row, null, false);
      expect(v.watch).toMatch(/^Being tested on paper · /);
      expect(v.take).toBeNull();
      expect(row.approvable).toBe(false);
      expect(row.approval.mode).toBe('none');
      expect([v.line2, row.sub, row.side, v.watch, v.paper].join(' ')).not.toMatch(/\bbuy\b/i);
      const decision = M.caseSteps(row, src, {now: NOW}).find(s => s.id === 'decision');
      expect((decision.actions || []).map(a => a.id)).not.toEqual(expect.arrayContaining(['approve']));
      expect((decision.actions || []).map(a => a.id)).not.toEqual(expect.arrayContaining(['override']));
    }
    expect(M.rowView(desk.byKey.get('q:E-W1'), null, false).watch).toBe('Being tested on paper · Entry not triggered: wait for 121.68');
    expect(M.rowView(desk.byKey.get('q:E-H1'), null, false).watch).toBe('Being tested on paper · Backtest loses: −₹380/lot after costs');
    expect(desk.byKey.get('q:E-W1').side).toBe('CE · bullish');
  });
  it('T-2112: a watched card shows its paper line, labelled paper; a TAKE card shows none', () => {
    expect(M.rowView(desk.byKey.get('q:E-H1'), null, false).paper).toBe(HELD.paper);
    expect(M.rowView(desk.byKey.get('q:E-H1'), null, false).paper).toMatch(/\(paper\)/);
    expect(M.rowView(desk.byKey.get('q:E-T1'), null, false).paper).toBe('');
  });
});

describe('T-2111 the sound is the server TAKE transition, once', () => {
  it('chimes a TAKE row once per READY_TO_TAKE alert; a new WATCH card never chimes', () => {
    const st = {};
    FX.newIdeaIds([], st);
    expect(FX.newIdeaIds([WAIT], st)).toEqual([]);
    expect(FX.newIdeaIds([WAIT, TAKE], st)).toEqual(['E-T1']);
    expect(FX.newIdeaIds([WAIT, TAKE], st)).toEqual([]);
  });
});
