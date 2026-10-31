// T-373 / T-2243 (live 29 Oct 2026): an option card's case file shows the round trip at the stop and the premium
// break-even of 1 lot in plain words, from the server's sizing block (risk_budget.idea_sizing: loss_per_lot_at_stop,
// costs_per_lot, break_even_premium); and a view=desk entry card that carries its list-form status (idea_status word and
// reason, no lines) still reads its case detail. Fails on the old code: caseDetailNeeded was false for every such card
// (so no sizing ever reached the case file) and no line named the charges at the stop or a break-even premium. A held
// list card (T-2243, read_views DESK_HELD_LIST_CUT) gets its full records back when its case opens. SIMULATED data,
// fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-10-29T07:00:00Z');   // 12:30 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const FIGURES = {n: 203, t1_rate: 0.4089, break_even_t1_rate: 0.5446, expectancy: -292.23, stressed_expectancy: -582.83,
  as_of: '2026-10-28', source: 'PEER', peer_source: 'PEER:sector=SIMULATED (n 203)', symbol: 'SIMX'};
// the held card as view=desk sends it: cut records, list-form status, one reason, compact plain block
const HELD = {event_id: 'E-H1', status: 'HELD_BACKTEST', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(3), symbol: 'SIMX',
  desk_action: 'WATCH', watch_reason: 'Backtest loses: −₹292/lot after costs',
  idea_status: {status: 'SKIP', word: 'Skip'},
  plain: {q: [['RED', 'Backtest: SIMULATED lost money'], ['AMBER', 'Risk SIMULATED'], ['GREY', 'Unknown'], ['GREEN', 'On time']]},
  payload: {symbol: 'SIMX', event_type: 'NEW_IDEA', price: 21.9, idea_id: 'I-H1', kind: 'OPTION', side: 'BUY',
    contract: {tradingsymbol: 'SIMX26NOV900PE', exchange: 'NFO', option_type: 'PE', lot_size: 625, display_name: 'SIMX NOV 900 PE'},
    detail: {stop: 18.05, targets: [25.75, 27.65], reasons: ['SIMULATED first reason']},
    backtest_gate: {verdict: 'HOLD', code: 'UNPROVEN_FAMILY', mode: 'enforce_negative', family: 'SIMULATED_FAMILY'},
    backtest_hold: {code: 'NEGATIVE_EXPECTANCY_AFTER_COSTS', figures: FIGURES}}};
// GET /inbox/{event_id}: the full card
const SIZING = {fit: 'UNAVAILABLE', lots_that_fit: null, loss_per_lot_at_stop: 2406.25, costs_per_lot: 41.37, slippage_per_lot: 25.0,
  loss_per_lot_all_in: 2472.62, break_even_premium: 21.97, cash_per_lot: 13710.5, worst_case_per_lot: 13710.5, unavailable: {cash: 'SIMULATED'}};
const DETAIL = {state: 'ok', body: {...HELD, sizing: SIZING,
  idea_status: {status: 'SKIP', word: 'Skip', reason: 'no expectancy after costs: SIMULATED', lines: [{k: 'Status', v: 'Skip: SIMULATED'}]},
  plain: {questions: [{id: 'q1', colour: 'RED', answer_text: 'Backtest: SIMULATED lost money', basis: 'SIMULATED basis'}],
    next_text: 'SIMULATED next step', rupees: {at_stop: -2406, at_t1: 2406}},
  payload: {...HELD.payload, detail: {stop: 18.05, targets: [25.75, 27.65], reasons: ['SIMULATED first reason', 'SIMULATED second reason']},
    backtest_gate: {...HELD.payload.backtest_gate, reason: 'SIMULATED_FAMILY is UNPROVEN (SIMULATED)'},
    backtest_hold: {...HELD.payload.backtest_hold, reason: 'SIMULATED hold reason', figures: {...FIGURES, ci_low: -753.2}}}}};
const src = {session: {mode: 'LIVE', calendar_verified: true},
  monitor: {view: 'desk', config: {}, active: [], waiting: [], alerts: [], queue: {items: [], blocked: [], held: [HELD]}}};

describe('T-373 / T-2243 the case file of a view=desk entry card', () => {
  const desk = M.buildDesk(src, {now: NOW});
  const row = desk.rows.find(r => r.src && r.src.event_id === 'E-H1');

  it('reads its case detail although the list row carries its status word', () => {
    expect(row).toBeTruthy();
    expect(row.queueKind).toBe('held');
    expect(M.caseDetailNeeded(row, 'desk')).toBe(true);
    const merged = M.withCaseDetail(row, DETAIL, 'desk');
    expect(M.caseDetailNeeded(merged, 'desk')).toBe(false);          // the full status (with lines) is in now
  });

  it('a held card gets its full records back: every reason, the gate and hold reasons, the full plain block', () => {
    const s = M.withCaseDetail(row, DETAIL, 'desk').src;
    expect(s.sizing).toEqual(SIZING);
    expect(s.idea_status.lines).toHaveLength(1);
    expect(s.payload.detail.reasons).toEqual(['SIMULATED first reason', 'SIMULATED second reason']);
    expect(s.payload.backtest_gate.reason).toBe('SIMULATED_FAMILY is UNPROVEN (SIMULATED)');
    expect(s.payload.backtest_hold.reason).toBe('SIMULATED hold reason');
    expect(M.plainOf(s, null).next).toBe('SIMULATED next step');
    expect(s.payload.contract).toEqual(HELD.payload.contract);       // list fields stay the list row's
  });

  it('Risk and size says what the stop costs after charges and the break-even premium, in plain words', () => {
    const merged = M.withCaseDetail(row, DETAIL, 'desk');
    const risk = M.caseSteps(merged, src, {now: NOW}).find(x => x.id === 'risk');
    const line = risk.lines.find(l => l.k === 'If the stop fills');
    expect(line).toBeTruthy();
    // T-2507: rupees in the shared sentence format (lib/ui-core/money.js sentenceMoney: whole rupees)
    expect(line.v).toBe('−₹2,448 after charges (₹41 round-trip charges) · break-even premium 21.97');
  });

  it('says UNAVAILABLE instead of inventing charges', () => {
    expect(M.stopFillFacts({lossAtStop: 2406.25, costs: null, breakEvenPremium: null}))
      .toEqual({text: '−₹2,406 before charges; charges UNAVAILABLE', tone: 'act'});
    expect(M.stopFillFacts({server: false}).text).toBe('UNAVAILABLE (no server sizing)');
  });

  it('the held list card without its status reason takes its own backtest line as the Skip tooltip', () => {
    const view = M.rowView(row, null, false);
    expect(view.status.word).toBe('Skip');
    expect(view.status.title).toMatch(/^Backtest: SIMULATED_FAMILY · n 203 · T1 41% vs break-even 54%/);
  });
});
