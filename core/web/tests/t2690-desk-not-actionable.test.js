// T-2689 / T-2690 / T-2692 (owner 2 Nov 2026: "I take 'ready to take' cards and the stock moves the opposite way"): a card
// the server marks not actionable (desk_action.py not_actionable: premium already ran, missed - arrived late, against the
// market now, too close to the plan exit, target already hit, watch card) is greyed with that marker as its chip and no
// take wording or Approve; every entry card says "alert price X, now Y (+z%)"; old levels say so; the Ready lane names
// the book's direction count. Fails on the old code: the chip read "NOT TAKEABLE NOW" (or ENTRY REACHED), nothing was
// greyed, and neither the alert-vs-now line nor the book count existed. SIMULATED data, fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');

const NOW = Date.parse('2026-11-02T07:05:00Z');   // 12:35 IST
const at = min => new Date(NOW - min * 60000).toISOString();
const card = (id, min, over = {}) => ({event_id: `E-${id}`, status: 'PENDING_APPROVAL', category: 'OPTION_IDEA', segment: 'FNO', event_at: at(min),
  payload: {symbol: 'SIMCO', event_type: 'ACTIVATED', side: 'BUY', price: 110.55, idea_id: id,
    contract: {tradingsymbol: `SIMCO26NOV${id}CE`, option_type: 'CE', lot_size: 100, underlying: 'SIMCO'}, detail: {stop: 81.1, targets: [132.35]}},
  liquidity: {verdict: 'OK', bid: 117.0, ask: 117.2, ltp: 117.1, as_of: at(0)},
  risk_gate: {verdict: 'PASS', checks: []}, ...over});
const RAN = card('R1', 2, {desk_action: 'WATCH', not_actionable: 'Premium already ran',
  watch_reason: 'Premium already ran: alert price 110.55, now 117.20 (+6.0%); chase limit 5%'});
const AGAINST = card('A1', 1, {desk_action: 'WATCH', not_actionable: 'Against the market now',
  watch_reason: 'Against the market now: NIFTY broke its 5-min swing low 23,329.30 at 12:31 (now 23,301.60); this card is bullish.',
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: at(0)}});
const MISSED = card('M1', 14, {desk_action: 'WATCH', not_actionable: 'Missed', levels_age: 'Levels are 142 min old (computed 12:24, limit 30 min)',
  watch_reason: 'Missed - arrived 14 min late (signal bar 14:46, shown 15:00; cards older than 5 min are not offered)',
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: at(0)}});
const TAKE = card('T1', 1, {desk_action: 'TAKE', why_take: 'Risk checks pass · Liquid · Entry reached', risk_1_lot: {rupees: 2945, text: 'Risk 1 lot: ₹2,945'},
  liquidity: {verdict: 'OK', bid: 110.6, ask: 110.8, ltp: 110.7, as_of: at(0)}});
const src = {session: {mode: 'LIVE', calendar_verified: true}, limits: {},
  monitor: {config: {}, active: [], waiting: [], alerts: [], queue: {items: [RAN, AGAINST, MISSED, TAKE], blocked: [], hard_to_exit: [], held: [], notices: [], watch: [],
    book: {bullish: 99, bearish: 5, unknown: 0, text: 'today: 99 bullish / 5 bearish'}}}};
const desk = M.buildDesk(src, {now: NOW});
const row = id => desk.byKey.get(`q:E-${id}`);
const view = id => M.rowView(row(id), null, false);

describe('T-2690 a not-actionable card is greyed and names why', () => {
  it('the chip is the server marker, the row is dim, no Approve and no ENTRY REACHED', () => {
    for (const [id, chip] of [['R1', 'PREMIUM ALREADY RAN'], ['A1', 'AGAINST THE MARKET NOW'], ['M1', 'MISSED']]) {
      const r = row(id);
      expect(r.chip).toEqual({text: chip, tone: 'mute'});
      expect(r.dim).toBe(true);
      expect(r.approval.mode).toBe('none');
      expect(r.flags).not.toContain('ENTRY REACHED');
      expect(view(id).chips.map(c => c.text)).toContain(chip);
      expect(view(id).dim).toBe(true);
      expect(view(id).take).toBeNull();
    }
    expect(view('R1').watch).toBe('Being tested on paper · Premium already ran: alert price 110.55, now 117.20 (+6.0%); chase limit 5%');
  });
  it('old levels say how old they are', () => {
    expect(view('M1').levelsAge).toBe('Levels are 142 min old (computed 12:24, limit 30 min)');
    expect(row('M1').flags).toContain('LEVELS ARE 142 MIN OLD');
  });
  it('a TAKE card stays Ready to take, not dim', () => {
    expect(row('T1').chip.text).toBe('READY TO TAKE');
    expect(row('T1').dim).toBe(false);
    expect(desk.lanes.find(l => l.id === 'decide').rows.map(r => r.ideaId)).toEqual(['T1']);
  });
});

describe('T-2690 alert price against the price now', () => {
  it('every entry card with a live price shows it, side-signed', () => {
    expect(view('R1').alertNow).toBe('alert price 110.55, now 117.20 (+6.0%)');
    expect(view('T1').alertNow).toBe('alert price 110.55, now 110.80 (+0.2%)');
  });
  it('a card without a live price shows none', () => {
    const d = M.buildDesk({...src, monitor: {...src.monitor, queue: {...src.monitor.queue, items: [card('N1', 1, {liquidity: null, desk_action: 'WATCH', watch_reason: 'No live quote'})]}}}, {now: NOW});
    expect(M.rowView(d.byKey.get('q:E-N1'), null, false).alertNow).toBe('');
  });
});

describe('T-2689 the book direction count', () => {
  it('the Ready lane names it', () => {
    expect(desk.lanes.find(l => l.id === 'decide').note).toContain('Book today: 99 bullish / 5 bearish');
  });
  it('no count from the server: nothing is shown (never a zero)', () => {
    const d = M.buildDesk({...src, monitor: {...src.monitor, queue: {...src.monitor.queue, book: null}}}, {now: NOW});
    expect(String(d.lanes.find(l => l.id === 'decide').note || '')).not.toMatch(/Book/);
  });
});
