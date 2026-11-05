// T-2688 (owner decision 2 Nov 2026 night): idea types are watch only until proven on paper. A card the server marks
// "Watch only - type not proven" (desk_action.py not_actionable "unproven") is greyed with that chip, says why in plain
// words and offers no take wording or Approve; the Ready lane names the proven idea types (queue.proven_types.text).
// Fails on the old code: the lane note never named proven types. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-02T07:05:00Z');   // 12:35 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const WHY = 'Type not proven yet: 412 paper ideas, -0.21 R, -Rs 210 avg, but the rupee average after costs is not positive and the R average after costs is not positive';
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(1),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 110.55, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 81.1, targets: [132.35]}},
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: at(0)},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const UNPROVEN = card('U1', {desk_action: 'WATCH', not_actionable: 'Watch only - type not proven', watch_reason: WHY});
const src = proven => ({session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [UNPROVEN], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [],
    proven_types: proven}}});
const PROVEN = {proven: [{label: 'Staged breakout (option buy)', n: 41, mean_net_rupees: 120}],
  text: 'Proven idea types: Staged breakout (option buy) 41 ideas, +0.12 R, +Rs 120 avg'};

describe('T-2688 an unproven idea type is watch only', () => {
  const desk = M.buildDesk(src(PROVEN), {now: NOW});
  const row = desk.byKey.get('q:E-U1');
  const view = M.rowView(row, null, false);
  it('the card is greyed with the plain marker, no Approve, and says why', () => {
    expect(row.chip).toEqual({text: 'WATCH ONLY - TYPE NOT PROVEN', tone: 'mute'});
    expect(row.dim).toBe(true);
    expect(row.approval.mode).toBe('none');
    expect(view.take).toBeNull();
    expect(view.watch).toContain(WHY);
  });
  it('the Ready lane names the proven idea types', () => {
    expect(desk.lanes.find(l => l.id === 'decide').note).toContain('Proven idea types: Staged breakout (option buy) 41 ideas, +0.12 R, +Rs 120 avg');
  });
  it('none proven: the lane says so', () => {
    const none = M.buildDesk(src({proven: [], text: 'Proven idea types: none yet (each needs 30+ paper ideas whose rupee average and R average after costs are both positive, and a backtest of the type that makes money after costs); every card is watch only'}), {now: NOW});
    expect(none.lanes.find(l => l.id === 'decide').note).toContain('Proven idea types: none yet');
  });
  it('no answer from the server: no proven line is invented', () => {
    const missing = M.buildDesk(src(null), {now: NOW});
    expect(String(missing.lanes.find(l => l.id === 'decide').note || '')).not.toMatch(/Proven idea types/);
  });
});
