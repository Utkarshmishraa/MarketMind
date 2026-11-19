// T-3923 (live 17 Nov 2026, Ideas, Watch row Buy AARTIPHARM, a NIFTY 500 cash stock): the Money card read "1 lot needs
// (margin) Not available: the contract's exchange and trading symbol are not given", "Break-even premium Not available",
// "per lot" on every row, under the title "Money needed per lot" with the badge "Act now" on a Watch idea. A cash stock
// has no lot, no premium and no margin: it is sized in shares, as the server's sizing says (unit 'shares', entry_facts).
// Fails on the old code: marginRequest asked Kite's margin for a stock buy, sizeView drew the option template, the
// card's title and urgency never followed the idea. Fixed SIMULATED bodies, no clock, no browser, no pixels.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup as render} from 'react-dom/server';
import SIZE from '../lib/desk-logic/size-view.js';
import {ideaCards} from '../components/desk/case/IdeaCase';
import {Drawn} from '../components/desk/case/SizeCard';
import {sizeTitle, urgencyOf} from '../components/desk/case/case-model';
import {decisionFacts} from '../components/desk/desk-view-model';
import {takeSummary} from '../components/desk/take-summary';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ');
const OPTION_WORDS = /\blots?\b|premium|margin/i;

// the stock sizing core/ideas/risk_budget.item_sizing serves (kind EQUITY, lot size 1): the option fields stay empty
const STOCK = {unit: 'shares', cash_per_lot: null, lots_that_fit_by_cash: null, loss_per_lot_at_stop: 66, loss_per_lot_all_in: null,
  costs_per_lot: null, break_even_premium: null, one_lot_notional: 1030.9, margin_per_lot: null,
  unavailable: {costs: 'charges and slippage are modelled for option buying only', margin: 'margin not read'},
  entry_facts: {unit: 'share', one_lot_cost: 1030.9, loss_at_stop_per_lot: 66, charges_per_lot: 1.42, worst_case_per_lot: 1031.48,
    lots_cash_covers: 96, charges_basis: 'round trip, entry to stop, intraday (MIS) basis (config/costs.yaml)', unknown: {}}};
const SUBJECT = {sizing: STOCK, option: false, side: 'BUY', exchange: 'NSE', tradingsymbol: null, lotSize: null, entry: 1030.9, stop: 964.9};
const BUDGET = {live_cash: 100000, capital: {live_cash: 100000}};
const IDEA = {event_id: 'S1', idea_id: 'I-S1', lane: 'watch', head: {label: 'Buy AARTISIM (SIMULATED)', side: 'BUY', symbol: 'AARTISIM'},
  cards: [{id: 'decision', title: 'Decision', verdict: {tone: 'act', text: 'Watch: not ready to take yet'}},
    {id: 'levels', title: 'Trade levels', note: 'price in ₹, per share', rows: [{key: 'stop', label: 'Stop', value: '964.90', sub: '-₹66.00 per share'}]}],
  size: SUBJECT, strike: null};

describe('a cash stock idea is sized in shares', () => {
  it('asks no margin for a stock buy; a stock short and an option sell still do', () => {
    expect(SIZE.marginRequest(SUBJECT)).toBe(null);
    expect(SIZE.marginRequest({...SUBJECT, side: 'SELL', tradingsymbol: 'AARTISIM'})).toMatchObject({kind: 'EQUITY', side: 'SELL', lot_size: 1});
    expect(SIZE.marginRequest({option: true, side: 'SELL', exchange: 'NFO', tradingsymbol: 'NIFTY26N1025300CE', lotSize: 75})).toMatchObject({kind: 'OPTION'});
  });

  it('draws per-share rows: the price with buy charges, the risk per share, the shares the cash covers; no lot, premium or margin row', () => {
    const v = SIZE.sizeView(STOCK, {budget: BUDGET, room: {state: 'OK', left: 1000}});
    expect(v.unit).toBe('share');
    expect(v.margin).toBe(false);
    expect(v.rows.map(r => r.key)).toEqual(['need', 'risk', 'charges', 'covers', 'room']);   // no break-even premium row
    const row = key => v.rows.find(r => r.key === key);
    expect(row('need').label).toBe('1 share needs (cash)');
    expect(row('need').value).toMatch(/1,031.*the price and buy charges, intraday rates/);
    expect(row('risk').value).toMatch(/66 per share before charges/);
    expect(row('charges').value).toMatch(/per share, in and out \(intraday rates\)/);
    expect(row('covers').value).toMatch(/^96 shares/);
    expect(row('room').value).toBe('15 shares');                                             // 1,000 of room / 66 a share
    const drawn = text(render(<Drawn v={v} />));
    expect(drawn).not.toMatch(OPTION_WORDS);
    expect(render(<Drawn v={v} />)).toContain('data-unit="share"');
  });

  it('a share fact the server could not work out says so in plain words, never a lot or a file name', () => {
    const bare = {...STOCK, entry_facts: {unit: 'share', one_lot_cost: 1030.9, unknown: {lots_cash_covers: 'Kite live cash not read'}}};
    const v = SIZE.sizeView(bare, {});
    const all = v.rows.map(r => `${r.label} ${r.value}`).join(' | ');
    expect(all).toMatch(/1 share needs \(cash\) .*the price, before charges/);
    expect(all).toContain('Not available: the charge rates could not be read');
    expect(all).not.toMatch(/\blots?\b|premium|\.yaml/i);
  });

  it('an option idea keeps its per-lot card unchanged', () => {
    const v = SIZE.sizeView({cash_per_lot: 9100, loss_per_lot_all_in: 1500, costs_per_lot: 56, break_even_premium: 121.3, lots_that_fit_by_cash: 4}, {});
    expect(v.unit).toBe('lot');
    expect(v.rows.map(r => r.key)).toEqual(['need', 'risk', 'charges', 'breakeven', 'covers', 'room']);
    expect(v.rows[0].label).toBe('1 lot needs (cash)');
    expect(v.rows[1].value).toMatch(/per lot with charges/);
  });
});

describe('the Money card follows the idea', () => {
  it('is titled per share for a stock and is never more urgent than the idea on the list', () => {
    expect(sizeTitle('shares')).toBe('Money needed per share');
    expect(sizeTitle(undefined)).toBe('Money needed per lot');
    const watch = ideaCards(IDEA, {band: 'watch'});
    const size = watch.find(c => c.id === 'size');
    expect(size.title).toBe('Money needed per share');
    expect(size.urgency).toBe('watch');                                  // old: 'act' on a Watch idea
    expect(watch.find(c => c.id === 'decision').urgency).toBe('watch');
    expect(ideaCards(IDEA, {band: 'act'}).find(c => c.id === 'size').urgency).toBe('act');
    expect(ideaCards(IDEA).find(c => c.id === 'size').urgency).toBe('act');   // band not known: the card's own urgency
    expect(urgencyOf('levels', 'info')).toBe('info');
    expect(urgencyOf('levels', 'act')).toBe('watch');                    // a card is never raised above its own urgency
    expect(urgencyOf('events', 'watch')).toBe('info');
  });

  it('the decision glance and the Take this? summary say share for a stock', () => {
    const row = {key: 'idea:S1', band: 'act', kind: 'idea', label: 'Buy AARTISIM (SIMULATED)', status: 'Ready',
      numbers: [{name: 'Entry', value: '1,030.90'}, {name: 'Stop', value: '964.90'}],
      decision: {risk: 'Risk 1 share: ₹66 (entry to stop, before costs)'}};
    expect(decisionFacts(row, 0).find(f => f.key === 'risk')).toMatchObject({label: 'Risk for 1 share', value: '₹66 (entry to stop, before costs)'});
    const option = {...row, decision: {risk: 'Risk 1 lot: ₹1,444 (costs and slippage in)'}};
    expect(decisionFacts(option, 0).find(f => f.key === 'risk')).toMatchObject({label: 'Risk for 1 lot', value: '₹1,444 (costs and slippage in)'});
    const size = SIZE.sizeView(STOCK, {budget: BUDGET, room: {state: 'OK', left: 1000}});
    const facts = takeSummary({row, idea: IDEA, size}).facts;
    expect(facts.find(f => f.key === 'room')).toMatchObject({label: 'Shares your room allows', value: '15 shares'});
    expect(facts.map(f => `${f.label} ${f.value}`).join(' ')).not.toMatch(OPTION_WORDS);
  });
});
