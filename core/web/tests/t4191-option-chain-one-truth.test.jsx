// T-4191 (session check A, 19 Nov 2026, Option chain): the page contradicted itself. A BANKEX card under a NIFTY 50
// heading, three spot values, 'OTT Bearish' with the index above its OTT line, five 'Short buildup' puts beside a tab that
// said none, the same strike for the most puts and the most calls, no way to pick another index on the pages of indices
// that have no option data. T-3785 (reopened): the model volatility says where the option price comes from. SIMULATED
// fixtures, no clock, no pixels. Each case fails on the old code (see the comment on it).
import {describe, expect, it} from 'vitest';
import {renderWithQuery} from './support/render-query';
import {ConfluenceSummary, ConfluenceView} from '../components/market-insight/OptionConfluenceTab.jsx';
import AtmSignalsTable, {CorridorSummary, noneLine} from '../components/market-insight/AtmSignalsTable.jsx';
import {PageSpotContext} from '../components/market-insight/ui.jsx';
import {optionsKpis} from '../components/market-insight/options-model.js';
import {ivBasisLine, ivLabel, modelIvNote} from '../components/market-insight/lib/labels.js';
import {IndexPicks, optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import * as F from './market-insight-fixtures.js';

const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/\s+/g, ' ');
const INDICES = [
  {symbol: 'NIFTY', label: 'NIFTY 50', recorded: true}, {symbol: 'BANKEX', label: 'BANKEX', recorded: true},
  {symbol: 'NIFTYNXT50', label: 'NIFTY Next 50', recorded: false}, {symbol: 'SENSEX50', label: 'SENSEX 50', recorded: false}];

describe('T-4191: the chosen index drives every card', () => {
  it('the confluence card inside the page has no index chips of its own (old: a BANKEX card under a NIFTY 50 heading)', () => {
    const view = compact => text(renderWithQuery(<ConfluenceView symbol="NIFTY" setSymbol={() => {}} range={2} setRange={() => {}} filter="ALL" setFilter={() => {}}
      data={F.CONFLUENCE} error="" loading={false} session={F.OPEN} now={F.NOW} compact={compact} />));
    expect(view(true)).not.toContain('BANKEX');
    expect(view(true)).not.toContain('Confluence index');
    expect(view(false)).toContain('BANKEX');       // the card shown alone keeps its picker
  });
  it('a page of an index with no option data still offers every index to switch to (old: text only, no way out)', () => {
    const html = renderWithQuery(<IndexPicks symbol="NIFTYNXT50" indices={INDICES} />);
    expect(html).toContain('index=BANKEX');
    expect(text(html)).toContain('NIFTY 50');
    expect(text(html)).toContain('NIFTY Next 50 · not recorded');
    const screen = optionsScreen({symbol: 'NIFTYNXT50', symbols: ['NIFTYNXT50'], pair: null, q: 'q1', strike: null, ui: {learn: false, charts: []}, now: F.NOW,
      actions: {}, data: {oi: {data: null, error: 'Not tracked for this index', loading: false}, atm: F.q(null), chain: F.q(null), config: F.q(null), catalogue: F.q(null), decision: F.q(null), session: F.q(F.OPEN), smartMoney: F.q(null), direction: null},
      indices: INDICES, drawPending: true, placed: true});
    expect(screen.untracked).toBe(true);
    const card = screen.cards.find(c => c.id === 'notrecorded');
    expect(renderWithQuery(card.body)).toContain('data-index="BANKEX"');
  });
});

describe('T-4191: one spot on the page', () => {
  it('the matrix summary and the confluence price tile draw the page\'s spot, not each read\'s own', () => {
    const entry = {...F.ATM.data[0], spot_price: 25298.1};
    const conf = {...F.CONFLUENCE, spot_price: 25302.0};
    const page = {spot: 25296.6, at: '2026-11-19T11:08:00+05:30'};
    const both = (spot) => text(renderWithQuery(<PageSpotContext.Provider value={spot}><CorridorSummary entry={entry} /><ConfluenceSummary data={conf} /></PageSpotContext.Provider>));
    const one = both(page);
    expect(one).toContain('25,296.6');
    expect(one).not.toContain('25,298.1');      // old code: 25,298.1 here and 25,302.0 in the tile
    expect(one).not.toContain('25,302');
    expect(both(null)).toContain('25,298.1');   // a card shown alone draws its own read's
  });
});

describe('T-4191: the OTT and the build-up words agree', () => {
  it('an OTT state that the index price has left behind says so (old: "OTT Bearish" with the index above its line)', () => {
    const entry = {...F.ATM.data[0], spot_price: 25309.7, technical_indicators: {ott_state: 'BEARISH', ott_value: 25308.18, adx: 20, velocity: 'WEAK', adx_status: 'OK', ott_status: 'OK'}};
    const t = text(renderWithQuery(<CorridorSummary entry={entry} />));
    expect(t).toContain('the index is now above its OTT line');
    const agree = text(renderWithQuery(<CorridorSummary entry={{...entry, technical_indicators: {...entry.technical_indicators, ott_state: 'BULLISH'}}} />));
    expect(agree).not.toContain('is now above its OTT line');
  });
  it('a tab with no rows says how many legs show that flow in the matrix (old: "none near the price" beside five Short buildup puts)', () => {
    const put = {buildup: 'SHORT_BUILDUP'};
    const entry = {symbol: 'NIFTY', strikes_matrix: [1, 2, 3, 4, 5].map(k => ({strike: 25000 + k, call: {buildup: null}, put}))};
    expect(noneLine('SELLER', 'NIFTY', entry)).toContain('5 legs with short build-up, which on its own is not a rule match');
    expect(noneLine('BUYER', 'NIFTY', entry)).toBe('NIFTY 50: no long build-up pattern near the price right now.');
    expect(noneLine('SELLER', 'NIFTY', {strikes_matrix: []})).toBe('NIFTY 50: no short build-up pattern near the price right now.');
  });
  it('the same strike for the most puts and the most calls is said, not "clear" twice', () => {
    const oi = {...F.OI, walls: {...F.OI.walls, support_strike: 1570, resistance_strike: 1570}};
    const kpis = optionsKpis({symbol: 'NIFTYFPI', oiQuery: F.q(oi)});
    expect(kpis.find(k => k.id === 'puts').change).toBe('same strike as most calls');
    expect(kpis.find(k => k.id === 'calls').change).toBe('same strike as most puts');
    expect(optionsKpis({symbol: 'NIFTY', oiQuery: F.q(F.OI)}).find(k => k.id === 'puts').change).toBe('clear');
  });
});

describe('T-3785: the model volatility says where the option price comes from', () => {
  const parity = {model: 'BLACK_SCHOLES_PARITY_SPOT', label: 'model IV (spot implied by the at-the-money call/put pairs)', iv_spot: 25290.4, risk_free_rate: 0.0525, rate_source: 'RBI 91-day T-bill'};
  it('the label, the note and the line follow the served basis (old: "spot, no dividend" under a forward-priced IV)', () => {
    expect(ivLabel(parity)).toBe('model IV (expiry forward)');
    expect(ivBasisLine(parity)).toContain('put-call parity');
    expect(modelIvNote(parity)).toContain('put-call parity');
    expect(modelIvNote(parity)).not.toContain('no dividend,');
    expect(ivLabel(null)).toBe('model IV (spot, no dividend)');
    expect(ivBasisLine(null)).toBe('Priced from the index spot with no dividend.');
  });
  it('the strike matrix names it on its face and in each leg', () => {
    const t = text(renderWithQuery(<AtmSignalsTable data={F.ATM} loading={false} symbol="NIFTY" session={F.OPEN} now={F.NOW} ivBasis={parity} />));
    expect(t).toContain('put-call parity');
    expect(t).toContain('model IV (expiry forward) 11.8');
    expect(t).not.toContain('spot, no dividend');
  });
});
