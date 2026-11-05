// T-2889 (live 5 Nov 2026 09:46, monitor view=desk): 9 stock (EQUITY) cards showed no 'alert price vs now' although each row
// carried a live Kite equity_quote (PGIL 1367.9, KITE_WEBSOCKET); the stock-option cards did. Root cause: premiumFacts read
// only item.liquidity / item.quote_display (option quotes), never a stock card's item.equity_quote. A stock card past the
// chase limit is greyed by the same server marker and the same premium_chase check as an option card. Fails on the old
// code. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-05T04:16:00Z');   // 09:46 IST
const at = s => new Date(NOW - s * 1000).toISOString();
const stock = (id, ltp, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'STOCK_IDEA', segment: 'STOCK', event_at: at(120),
  payload: {symbol: 'PGILSIM', event_type: 'NEW_IDEA', kind: 'EQUITY', side: 'BUY', price: 1349.0, idea_id: id, detail: {stop: 1320.0, targets: [1400.0]}},
  equity_quote: {ltp, as_of: at(3), source: 'KITE_WEBSOCKET'},
  risk_gate: {verdict: 'PASS', checks: [{name: 'premium_chase', status: 'PASS', limit: 5.0}]}, desk_action: 'TAKE', ...over});
const OK = stock('S1', 1367.9);
const RAN = stock('S2', 1420.0, {desk_action: 'WATCH', not_actionable: 'Price already ran',
  watch_reason: 'Price already ran: alert price 1,349.00, now 1,420.00 (+5.3%); chase limit 5%',
  risk_gate: {verdict: 'FAIL', checks: [{name: 'premium_chase', status: 'FAIL', limit: 5.0, value: 5.26}]}});
const NONE = stock('S3', null, {equity_quote: {reason: 'no live price was returned for it'}});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [OK, RAN, NONE], blocked: [], hard_to_exit: [], held: [], notices: [], watch: []}}};
const desk = M.buildDesk(src, {now: NOW});
const row = id => desk.byKey.get(`q:E-${id}`);
const view = id => M.rowView(row(id), null, false);

describe('T-2889 a stock card reads its live equity quote', () => {
  it('price vs entry from the equity quote', () => {
    const p = M.premiumFacts(OK, NOW, 60);
    expect(p.live).toBe(1367.9);                            // old: null (no option quote on a stock card)
    expect(p.vsEntry).toBeCloseTo(1.4, 1);
    expect(p.chase).toBe(false);
    expect(view('S1').alertNow).toBe('alert price 1,349.00, now 1,367.90 (+1.4%)');
  });
  it('past the chase limit: the one premium_chase rule flags it and the server marker greys it', () => {
    expect(M.premiumFacts(RAN, NOW, 60).chase).toBe(true);
    expect(row('S2').chip).toEqual({text: 'PRICE ALREADY RAN', tone: 'mute'});
    expect(row('S2').dim).toBe(true);
    expect(view('S2').take).toBeNull();
  });
  it('an equity quote without a price is no price', () => {
    expect(M.premiumFacts(NONE, NOW, 60).live).toBeNull();
    expect(view('S3').alertNow).toBe('');
  });
});
