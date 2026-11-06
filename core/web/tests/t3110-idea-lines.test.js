// T-3110 (owner 6 Nov 2026: verification informs, it does not silence): the plain lines the server states on an idea's card (stock
// score, another idea type agrees, minutes to the plan exit) reach the Desk row whatever its verdict; test data shows none.
// Fails on the old code: the row had no such lines. Fixed clock, SIMULATED card.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-06T09:30:00Z');   // 15:00 IST
const AGREES = 'Another idea type agrees: Staged breakout (option buy) on SIMCO 100 CE, since 14:40';
const LEFT = '15 min left before the 15:15 plan exit';
const card = (id, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: new Date(NOW - 60000).toISOString(),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 110.55, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 81.1, targets: [132.35]}},
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: new Date(NOW).toISOString()},
  risk_gate: {verdict: 'PASS', checks: []}, desk_action: 'WATCH', watch_reason: 'Not proven', ...over});
const WITH = card('W1', {idea_lines: [AGREES, LEFT]});
const PLAIN = card('P1');
const TEST = card('T1', {idea_lines: [AGREES], test: true});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [WITH, PLAIN, TEST], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const view = id => M.rowView(desk.byKey.get(`q:E-${id}`), null, false);

describe('T-3110 an idea card states its plain lines', () => {
  it('the server lines reach the row view, in order', () => {
    expect(view('W1').ideaLines).toEqual([AGREES, LEFT]);
  });
  it('a card without lines has none, and a test row never shows them', () => {
    expect(view('P1').ideaLines).toEqual([]);
    expect(view('T1').ideaLines).toEqual([]);
  });
});
