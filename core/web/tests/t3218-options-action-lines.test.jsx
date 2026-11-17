// T-3218 (owner 7 Nov 2026: the Options page was "less product and more text": a user "does not understand what to do with
// this information"): every reading card leads with ONE plain line a call or put buyer can act on, derived from the chain
// data; the strike rows, counts, lakh units and legends are the card's drawer. Old code: the faces were the mirror bars
// ("+1.50 L 25000 +1.50 L", "outward = added · inward = cut"), the bullet lists and the gap sentence, and options-model.js
// had no lead functions. SIMULATED fixture payloads, fixed clock (F.NOW).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import * as model from '../components/market-insight/options-model.js';
import {ideasLead} from '../components/market-insight/research-model.js';
import {optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';

vi.setSystemTime(F.NOW);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/\s+/g, ' ').trim();
const near = (ce = {}, pe = {}) => {
  const blank = () => ({LONG_BUILDUP: [], SHORT_BUILDUP: [], SHORT_COVERING: [], LONG_UNWINDING: [], UNCLASSIFIED: []});
  return {strikes: 5, lines: [], counts: {ce: {...blank(), ...ce}, pe: {...blank(), ...pe}}};
};
const row = (strike, ce, pe) => ({strike, call: {oi_chg: ce}, put: {oi_chg: pe}});

describe('T-3218 the lead line of each Options card, from the chain data', () => {
  it('near-price signals: which way the positions lean, with the strongest one in words', () => {
    expect(model.nearPriceLead(near({}, {SHORT_BUILDUP: [25000]}))).toEqual({lean: 'up',
      text: 'Leans up: puts being written at 25,000, which fits a bet that the index stays above it.'});
    expect(model.nearPriceLead(near({LONG_BUILDUP: [25050, 25100]})).text)
      .toBe('Leans up: calls being bought at 25,050, 25,100, which fits buyers expecting a rise.');
    expect(model.nearPriceLead(near({SHORT_BUILDUP: [25100, 25150]}, {LONG_BUILDUP: [25000]})).text)
      .toBe('Leans down: calls being written at 25,100, 25,150, which fits a bet that the index stays below them.');
    // the fixture: calls bought at two strikes against calls written, puts bought and puts bought back: no clear side
    const fixture = model.nearPriceSignals(F.ATM.data[0], F.OI);
    expect(model.nearPriceLead(fixture)).toEqual({lean: 'mixed',
      text: 'No clear lean near the price: calls being bought at 24,950, 25,000, but calls being written at 25,050.'});
    expect(model.nearPriceLead(near({}, {SHORT_BUILDUP: [25000]}), {closed: true}).text).toMatch(/^Last session · Leans up/);
    expect(model.nearPriceLead(near())).toBeNull();
    expect(model.nearPriceLead(null)).toBeNull();
  });

  it('change in positions: how calls and puts near the price changed over the window', () => {
    const since = 'since 09:15 today';
    expect(model.changeLead({strikes_matrix: [row(25000, 100000, 300000), row(25050, 50000, 150000)]}, {since}).text)
      .toBe('Puts growing 3.0x faster than calls near the price since 09:15 today.');
    expect(model.changeLead({strikes_matrix: [row(25000, 150000, 150000)]}, {since}).text)
      .toBe('Calls and puts are growing at about the same pace near the price since 09:15 today.');
    expect(model.changeLead({strikes_matrix: [row(25000, 200000, -50000)]}, {since}).text)
      .toBe('Calls are being added and puts cut near the price since 09:15 today.');
    expect(model.changeLead({strikes_matrix: [row(25000, -1, -2)]}, {since}).text)
      .toBe('Positions near the price are being closed on both sides since 09:15 today: traders are getting out.');
    expect(model.changeLead({strikes_matrix: [row(25000, 100000, 300000)]}, {closed: true}).text).toMatch(/^Last session · Puts/);
    expect(model.changeLead({strikes_matrix: [{strike: 25000, call: {}, put: {}}]})).toBeNull();
    expect(model.changeLead(null)).toBeNull();
  });

  it('what this means: the room to the most crowded strikes in points, never the strikes (the KPI tiles own them)', () => {
    expect(model.roomLead(F.OI, {spot: 25010.5}).text)
      .toBe('Room: 190 pts up to most calls, 110 pts down to most puts.');
    expect(model.roomLead(F.OI, {spot: 25260}).text).toBe('The index is 60 pts above the strike with the most call positions.');
    expect(model.roomLead(F.OI, {spot: 24850}).text).toBe('The index is 50 pts below the strike with the most put positions.');
    expect(model.roomLead(F.OI, {spot: null}).text).toBe('The most put and the most call positions sit 300 points apart.');   // spot frozen
    expect(model.roomLead({walls: {}}, {spot: 25000})).toBeNull();
  });

  it('volatility by strike: what the contract last traded at, for one lot, and its volatility', () => {
    expect(model.costLead(F.CHAIN, {lotSize: 75}).text).toMatch(/^25,000 call: last traded ₹120\.50, ₹9,038 for one lot of 75\. Volatility [\d.]+% \(model\)\.$/);
    expect(model.costLead(F.CHAIN, {contract: {strike: 25000, type: 'PE'}}).text).toMatch(/^25,000 put: last traded ₹95\.00\. /);
    const noIv = {...F.CHAIN, strikes: F.CHAIN.strikes.map(r => ({...r, CE: {...r.CE, impliedVolatility: null}, PE: {...r.PE, impliedVolatility: null}}))};
    expect(model.costLead(noIv, {waiting: 'Waiting for traded option prices · Expected from 09:15'}).text)
      .toMatch(/Volatility: waiting for traded option prices · Expected from 09:15\.$/);
    expect(model.costLead(null)).toBeNull();
  });

  it('past ideas: open now and how the closed ones ended, in one line', () => {
    const r = (open, tone) => ({result: {open, tone}});
    expect(ideasLead([r(true, 'open'), r(false, 'win'), r(false, 'win'), r(false, 'loss')])).toBe('1 open now · of 3 closed: 2 booked a gain, 1 a loss');
    expect(ideasLead([r(false, 'flat')])).toBe('None open now · of 1 closed: 1 broke even');
    expect(ideasLead([r(false, 'none'), r(false, 'none')])).toBe('None open now · 2 closed, no paper result recorded');   // T-3813
    expect(ideasLead([r(false, 'win'), r(false, 'none')])).toBe('None open now · of 2 closed: 1 booked a gain, 1 with no paper result recorded');
  });
});

describe('T-3218 the card faces lead with the line; the raw numbers are the drawer', () => {
  const screen = () => optionsScreen({symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
    ui: {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false}, now: F.NOW, actions: new Proxy({}, {get: () => () => {}}),
    renderers: FIXTURE_RENDERERS, data: SCREEN_DATA, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, placed: true});
  // T-3403: the face opens with the card's "what this means for you" line (tests/t3403); the lead line follows it
  const face = card => text(renderToStaticMarkup(<>{card.body}</>).replace(/<p[^>]*data-meaning="[^"]*"[^>]*>[^<]*<\/p>/, ''));
  const drawer = card => text(renderToStaticMarkup(<>{card.detail}</>));

  it('each reading card face is its one lead line, with no strike rows, legends or lakh units', () => {
    const {cards} = screen();
    const by = id => cards.find(c => c.id === id);
    expect(face(by('signals'))).toBe('No clear lean near the price: calls being bought at 24,950, 25,000, but calls being written at 25,050.');
    expect(face(by('change'))).toBe('Calls and puts are growing at about the same pace near the price since 09:15 today.');
    expect(face(by('means'))).toBe('Room: 190 pts up to most calls, 110 pts down to most puts.');
    expect(face(by('iv'))).toMatch(/^25,000 call: last traded ₹120\.50, ₹9,038 for one lot of 75\./);
    for (const id of ['signals', 'change', 'means', 'iv']) {
      expect(face(by(id)), id).not.toMatch(/outward|inward|\+\d+\.\d+ L|\bOI\b|\bATM\b|build-?up|support|resistance/i);
      expect(drawer(by(id)), id).toContain('Untested; not advice.');
    }
    // the reasoning one tap away: every signal line, the mirror bars and the gap sentence are the drawers'
    expect(drawer(by('signals'))).toContain('Calls being bought at 24,950, 25,000');
    expect(drawer(by('change'))).toMatch(/outward = OI added/);
    expect(drawer(by('means'))).toContain('300 pts apart');
  });
});
