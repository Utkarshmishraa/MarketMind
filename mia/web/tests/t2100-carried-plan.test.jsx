// T-2100 (owner 28 Oct 2026): "even if I buy monthly expiry the system tells me to exit the trade at 3:15 — make the Desk
// aware of it and show how much I lose per day by holding the monthly expiry". A carried NRML option (the Tracker's
// time_facts.plan_exit_applies false, with its carry block) shows no plan-exit chip or "plan exit 15:15" line; the
// Trades card and the Desk MY TRADES row say instead "Monthly expiry 24 Nov · 20 sessions left", "Holding cost ≈ ₹1,234
// per lot per day (time decay, approximate)" and the gap note. Fails on the old code: timeState showed "plan exit
// UNAVAILABLE" / the 15:15 chip and neither page had a carry line. Mocked Tracker data (SIMULATED), fixed clock.
import {createRequire} from 'node:module';
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {configContext} from './support/config-context.js';
import {rowChip, timeState} from '../components/personal/model.js';
import {tradeCards} from '../components/personal/TradeFile.jsx';
import {DeskRow} from '../components/desk/DeskList.jsx';

const require = createRequire(import.meta.url);
const M = require('../lib/desk-logic/desk-model.js');
const {carryWords} = require('../lib/carry-words.js');

const NOW = Date.parse('2026-10-28T14:56:00+05:30');   // Wed 28 Oct, inside the old 15:15 reminder window
const config = configContext();
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const CARRIED = {
  plan_exit_applies: false, plan_exit_rule: 'NRML: a carried position (expiry 2026-11-24); the plan exit time applies to intraday plans only',
  plan_exit_at: null, minutes_to_plan_exit: null, minutes_before: 20, mis_applies: false, mis_note: 'NRML: not auto squared off by Zerodha; an open position carries overnight (D-001)',
  fo_close_at: '15:30', expires_today: false, dte_trading: 20, unavailable: {},
  carry: {expiry: '2026-11-24', expiry_kind: 'MONTHLY', sessions_left: 20, plan_exit_hhmm: '15:15', holding_cost_rupees_per_lot_day: 1234,
    holding_cost_label: 'approximate: Black-Scholes calendar-day time decay (theta) x lot size (MODELLED)',
    gap_note: 'Overnight gap risk: the stop does not protect against a gap', unavailable: {}},
};
const INTRADAY = {plan_exit_applies: true, plan_exit_at: '2026-10-28T15:15+05:30', minutes_to_plan_exit: 19, minutes_before: 20,
  mis_applies: true, mis_square_off_at: '15:26', fo_close_at: '15:30', expires_today: false, unavailable: {}};
const position = (tf, product) => ({id: 'P1', status: 'OPEN', kind: 'OPTION', side: 'BUY', product, tradingsymbol: 'NIFTY26NOV25000CE',
  display_name: 'NIFTY NOV 25000 CE (SIMULATED)', underlying: 'NIFTY', option_type: 'CE', expiry: '2026-11-24', quantity: 65, lots: 1,
  lot_size: 65, avg_price: 420, ltp: 431, opened_at: '2026-10-28T10:05:00+05:30', levels: {stop: 380, targets: [470, 510, 560]},
  risk_now: {stop: 380, r_multiple_now: 0.28}, time_facts: tf, events: []});

describe('T-2100 a carried monthly option has no 15:15 exit and shows its holding cost', () => {
  it('carryWords puts the Tracker numbers into plain words; an intraday plan has none', () => {
    const w = carryWords(CARRIED);
    expect(w.expiry).toBe('Monthly expiry 24 Nov · 20 sessions left');
    expect(w.cost).toBe('Holding cost ≈ ₹1,234 per lot per day (time decay, approximate)');
    expect(w.gap).toBe('Overnight gap risk: the stop does not protect against a gap');
    expect(carryWords(INTRADAY)).toBeNull();
    expect(carryWords({...CARRIED, carry: {...CARRIED.carry, expiry_kind: 'WEEKLY', sessions_left: 1}}).expiry).toBe('Weekly expiry 24 Nov · 1 session left');
  });

  it('T-2500: the carried wording names the Tracker plan exit time, never a literal 15:15', () => {
    const at = hhmm => carryWords({...CARRIED, carry: {...CARRIED.carry, plan_exit_hhmm: hhmm}}).noPlanExit;
    expect(at('15:30')).toBe('Carried position: no 15:30 exit (the plan exit time is for intraday plans)');
    expect(at('15:30')).not.toContain('15:15');
    expect(at(undefined)).toBe('Carried position: no plan exit (the plan exit time is for intraday plans)');
  });

  it('Trades: no plan-exit chip or line for the carried leg; the MIS leg keeps PLAN EXIT IN 19 MIN', () => {
    const carried = {kind: 'open', p: position(CARRIED, 'NRML')};
    const ts = timeState(carried.p, NOW, config);
    expect(ts.tier).toBeNull();
    expect(ts.line).toContain('Carried position: no 15:15 exit');
    expect(ts.line).not.toMatch(/plan exit (15:15|UNAVAILABLE|time not readable)/i);
    expect(rowChip(carried, {now: NOW, config}).word).not.toMatch(/PLAN EXIT|TIME EXIT/);
    const mis = {kind: 'open', p: position(INTRADAY, 'MIS')};
    expect(rowChip(mis, {now: NOW, config}).word).toBe('PLAN EXIT IN 19 MIN');
    expect(timeState(mis.p, NOW, config).carry).toBeNull();
  });

  it('Trades position card renders the three carry lines', () => {
    const ctx = {config, now: NOW, phone: false, day: {}, learn: false, strip: {}};
    const html = text(renderToStaticMarkup(<>{tradeCards({id: 'P1', kind: 'open', p: position(CARRIED, 'NRML')}, ctx).map(c =>
      <article key={c.id}>{c.body}{c.full || null}</article>)}</>));
    expect(html).toContain('Monthly expiry 24 Nov · 20 sessions left');
    expect(html).toContain('Holding cost ≈ ₹1,234 per lot per day (time decay, approximate)');
    expect(html).toContain('Overnight gap risk: the stop does not protect against a gap');
    const mis = text(renderToStaticMarkup(<>{tradeCards({id: 'P2', kind: 'open', p: position(INTRADAY, 'MIS')}, ctx).map(c =>
      <article key={c.id}>{c.body}</article>)}</>));
    expect(mis).not.toContain('Holding cost');
  });

  it('Desk MY TRADES row shows the carry line from the monitor row time facts', () => {
    const active = {...position(CARRIED, 'NRML'), key: 'P1', position_id: 'P1', name: 'NIFTY NOV 25000 CE (SIMULATED)',
      level_sources: {mia: {stop: 380, targets: [470, 510, 560]}, yours: {}}, r_multiple_now: 0.28, alerts: []};
    const d = M.buildDesk({monitor: {view: 'desk', config: {}, active: [active], alerts: [], waiting: [], queue: {}}, ideas: [], history: []}, {now: NOW});
    const row = d.rows.find(r => r.kind === 'position');
    const v = M.rowView(row, null, false);
    expect(v.carry).toBe('Monthly expiry 24 Nov · 20 sessions left · Holding cost ≈ ₹1,234 per lot per day (time decay, approximate) · Overnight gap risk: the stop does not protect against a gap');
    const html = text(renderToStaticMarkup(<DeskRow row={row} selected={false} glossary={null} onSelect={() => {}} />));
    expect(html).toContain('Monthly expiry 24 Nov · 20 sessions left');
    const mis = M.buildDesk({monitor: {view: 'desk', config: {}, active: [{...active, product: 'MIS', time_facts: INTRADAY}], alerts: [], waiting: [], queue: {}}, ideas: [], history: []}, {now: NOW});
    expect(M.rowView(mis.rows.find(r => r.kind === 'position'), null, false).carry).toBe('');
  });
});
