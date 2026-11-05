// @vitest-environment node
// T-2961 (research batch 6 Nov 2026: every NIFTY BANK opening-range and staged variant lost in the holdout, the loss
// after BANKNIFTY weekly options ended in Nov 2024, NSE/FAOP/64506): such a card shows the server's "No backtest support
// since ..." line in its Verdict step and stays listed (Being tested on paper), never hidden. Fails on the old code: the
// Verdict step had no such line. SIMULATED data, fixed clock; behaviour only, no pixels.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T05:00:00Z');   // 10:30 IST
const LINE = 'No backtest support since BANKNIFTY weekly options ended (Nov 2024, NSE/FAOP/64506)';
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO',
  event_at: new Date(NOW - 120000).toISOString(),
  payload: {symbol: 'BANKNIFTY', family: 'STAGED_BREAKOUT', event_type: 'ACTIVATED', side: 'BUY', price: 310.5, idea_id: id,
    contract: {tradingsymbol: `BANKNIFTY26NOV${id}CE`, option_type: 'CE', lot_size: 30, underlying: 'BANKNIFTY'}, detail: {stop: 250, targets: [400]}},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const BANK = card('B1', {desk_action: 'WATCH', not_actionable: 'No backtest support', watch_reason: LINE, backtest_support: LINE});
const OTHER = card('N1', {desk_action: 'WATCH', watch_reason: 'x'});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [BANK, OTHER], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const row = id => desk.rows.find(r => r.ideaId === id);
const verdictOf = id => M.caseSteps(row(id), src, {now: NOW}).find(s => s.id === 'decision');

describe('T-2961: NIFTY BANK opening-range and staged cards say they have no backtest support', () => {
  it('the card stays listed and its Verdict carries the line', () => {
    expect(desk.lanes.find(l => l.id === 'watch').rows.map(r => r.ideaId)).toContain('B1');
    const v = verdictOf('B1');
    expect(v.chip.text).toBe('BEING TESTED ON PAPER');
    expect(v.lines).toContainEqual(expect.objectContaining({k: 'Backtest support', v: LINE}));
    expect(v.headline).toContainEqual(expect.objectContaining({k: 'Backtest support', v: LINE}));
  });
  it('a card without the server line shows none', () => {
    expect(row('N1').backtestSupport).toBe('');
    expect(verdictOf('N1').lines.map(l => l.k)).not.toContain('Backtest support');
  });
});
