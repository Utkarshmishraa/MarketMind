// T-2128 / T-2131: GET /monitor sends market-wide facts once (body.shared, orchestrator/ideas/monitor_shared.py). The Desk
// joins them back (desk-rows.js joinSharedFacts), so the India VIX line, the Events line and the quote limits read the
// same as when every card carried its own copy. Fails on the old reader: a shared body showed no VIX line and
// "limit ≥ — lots". SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-28T05:00:00Z');   // 10:30 IST
const VIX = {state: 'OK', close: 12.5, session: '2026-10-27', change_pct: -1.2, percentile_1y: 20, n: 250, label: 'context only'};
const LIMITS = {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 250};
const RBI = {kind: 'RBI_POLICY', date: '2026-10-30', label: 'RBI MPC policy decision', symbol: null, sources: ['rbi_mpc']};
const card = id => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: new Date(NOW - 60000).toISOString(),
  desk_action: 'WATCH', watch_reason: 'Entry not triggered',
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 120, idea_id: id,
    contract: {tradingsymbol: `SIMCO26OCT${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []},
  liquidity: {verdict: 'OK', bid: 119.5, ask: 120, spread_pct: 0.42, volume_lots: 900, oi_lots: 4000, lot_size: 100, limits: LIMITS},
  vix: VIX, event_check: {flag: 'RBI_POLICY', state: 'EVENT', detail: 'RBI MPC policy decision on 30 Oct', events: [RBI]}});
const monitor = queue => ({config: {}, active: [], waiting: [], alerts: [], queue: {blocked: [], hard_to_exit: [], held: [], notices: [], watch: [], ...queue}});
// the server's shape of the same two cards: the facts once, each card without them
const strip = c => {
  const {vix, ...rest} = c;
  const {limits, ...liq} = c.liquidity;
  return {...rest, liquidity: liq, event_check: {...c.event_check, events: ['RBI_POLICY|2026-10-30|']}};
};
const SHARED = {rule: 'market-wide facts sent once', events: {'RBI_POLICY|2026-10-30|': RBI},
  facts: {vix: {path: [], key: 'vix', value: VIX}, liquidity_limits: {path: ['liquidity'], key: 'limits', value: LIMITS}}};

const evidence = (mon, id) => {
  const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {}, monitor: mon};
  const desk = M.buildDesk(src, {now: NOW});
  const row = desk.byKey.get(`q:E-${id}`);
  return M.caseSteps(row, src, {now: NOW}).find(s => s.id === 'evidence').lines.map(l => `${l.k}: ${l.v}`);
};

describe('T-2128 the Desk reads market-wide facts sent once', () => {
  const inline = monitor({items: [card('A1'), card('A2')]});
  const shared = {...monitor({items: [strip(card('A1')), strip(card('A2'))]}), shared: SHARED};

  it('the evidence lines (India VIX, Events, spread and volume limits) are the same as with per-card copies', () => {
    const want = evidence(inline, 'A2');
    expect(want.find(l => l.startsWith('India VIX: '))).toMatch(/^India VIX: 12\.50 \(close 2026-10-27\)/);
    expect(want.find(l => l.startsWith('Events: '))).toBe('Events: RBI MPC policy decision on 30 Oct · information only');
    expect(want.find(l => l.startsWith('Volume / OI: '))).toContain('(limit ≥ 100 lots)');
    expect(evidence(shared, 'A2')).toEqual(want);
  });

  it('joins each card back exactly and never lends a fact to a card that has none (null)', () => {
    const bare = {...strip(card('B1')), vix: null, liquidity: {verdict: 'NO_QUOTE', limits: null}};
    const joined = M.joinSharedFacts({...shared, queue: {...shared.queue, watch: [bare]}});
    expect(joined.queue.items[0]).toEqual(card('A1'));
    expect(joined.queue.watch[0].vix).toBeNull();
    expect(joined.queue.watch[0].liquidity.limits).toBeNull();
    expect(M.joinSharedFacts(inline)).toBe(inline);   // a body without `shared` is returned as it is
  });
});
