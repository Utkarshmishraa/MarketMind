// T-991: an option entry card carries the server's near-ban warning (orchestrator/ban_list.py near_ban_fact: NSE's MWPL
// and Future Equivalent OI, dated) and the Desk evidence shows it as one plain line. A card without the block (unknown,
// or below NSE's 60% alert level) shows no ban-level line, never a 0. Fails on the old reader (no line).
// SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-28T05:00:00Z');   // 10:30 IST
const LIMITS = {max_spread_pct: 2, min_volume_lots: 100, min_oi_lots: 250};
const NEAR = {state: 'NEAR', pct: 72.4, as_of: '2026-10-27', information_only: true,
  text: 'Near the F&O ban: open interest at 72.4% of the market-wide limit (NSE, as of 2026-10-27); new positions are barred at 95%'};
const card = (id, extra) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
  event_at: new Date(NOW - 60000).toISOString(), desk_action: 'WATCH', watch_reason: 'Entry not triggered',
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 120, idea_id: id,
    contract: {tradingsymbol: `SIMCO26OCT${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 100, targets: [150]}},
  risk_gate: {verdict: 'PASS', checks: []},
  liquidity: {verdict: 'OK', bid: 119.5, ask: 120, spread_pct: 0.42, volume_lots: 900, oi_lots: 4000, lot_size: 100, limits: LIMITS},
  ...extra});
const monitor = items => ({config: {}, active: [], waiting: [], alerts: [],
  queue: {items, blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}});
const evidence = (mon, id) => {
  const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {}, monitor: mon};
  const row = M.buildDesk(src, {now: NOW}).byKey.get(`q:E-${id}`);
  return M.caseSteps(row, src, {now: NOW}).find(s => s.id === 'evidence').lines.map(l => `${l.k}: ${l.v}`);
};

describe('T-991 near-ban line on option cards', () => {
  it('shows the server text with its as-of date', () => {
    const lines = evidence(monitor([card('N1', {near_ban: NEAR})]), 'N1');
    expect(lines).toContain(`F&O ban level: ${NEAR.text}`);
  });

  it('shows nothing when the card has no near-ban block (unknown or below 60%)', () => {
    const lines = evidence(monitor([card('N2')]), 'N2');
    expect(lines.some(l => l.startsWith('F&O ban level'))).toBe(false);
  });
});
