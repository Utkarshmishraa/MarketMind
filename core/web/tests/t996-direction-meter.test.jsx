// T-996 (owner 17 Oct 2026): a direction meter per index (down / neutral / up) from the rule decision the market-data
// service already serves (signals/decision/<index>), shown on the Options page as "Direction by index", labelled as not
// tested on past data. Old code: no meter model, no card (the decision's lean was a 12 px chip in one drawer, for the
// picked index only). SIMULATED decision bodies shaped like the live answer, fixed clock (F.NOW).
import {describe, expect, it, vi} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {agreementText, directionMeter, directionMeters, meterInputs, METER_INDICES} from '../components/market-insight/direction-meter.js';
import {CHAIN_INDEX_LIST} from '../lib/indices.js';
import {DirectionDetail, DirectionMeters} from '../components/market-insight/DirectionMeters.jsx';
import {optionsScreen} from '../components/market-insight/InsightScreen.jsx';
import {FIXTURE_RENDERERS, SCREEN_DATA} from './market-insight-screen-fixtures.jsx';
import * as F from './market-insight-fixtures.js';

vi.setSystemTime(F.NOW);
const text = html => html.replace(/<[^>]+>/g, ' ').replace(/&amp;/g, '&').replace(/&#x27;/g, "'").replace(/&rsquo;/g, '’').replace(/\s+/g, ' ').trim();

const comp = (id, vote, weight, extra = {}) => ({id, label: id.toUpperCase(), vote, weight_pct: weight, status: 'OK', ...extra});
const decision = (score, direction, components) => ({data: {symbol: 'X', confluence_score: score, direction, timestamp: '2026-10-07T05:00:00+00:00',
  cutoffs: {direction_bullish_at_least: 60, direction_bearish_at_most: 40, status: 'UNCALIBRATED'}, components}, error: '', loading: false});
const BULL = decision(79.8, 'BULLISH', [
  comp('pcr_oi', 0, 13.5), comp('pcr_volume', -1, 13.5), comp('writer_pressure', 1, 26.9),
  comp('buildup_flow', 0, null),                                     // shown, not voted: left out
  comp('underlying_alphatrend', 1, 15.4), comp('underlying_trenddir', 1, 15.4), comp('option_trend', 1, 15.4),
  comp('wall_position', 0, null),
]);

describe('T-996 direction meter model', () => {
  it('reads only the voted inputs, each in plain words with its vote', () => {
    const inputs = meterInputs(BULL.data);
    expect(inputs.map(i => i.id)).toEqual(['pcr_oi', 'pcr_volume', 'writer_pressure', 'underlying_alphatrend', 'underlying_trenddir', 'option_trend']);
    expect(inputs[0]).toEqual({id: 'pcr_oi', label: 'Puts vs calls held near the price', vote: 'neutral', reason: ''});
    expect(inputs.map(i => i.vote)).toEqual(['neutral', 'down', 'up', 'up', 'up', 'up']);
    expect(agreementText(inputs)).toBe('4 up · 1 down · 1 neutral');
    // no banned code (PCR, OI, ATM) on the face words
    for (const i of inputs) expect(i.label).not.toMatch(/\b(PCR|OI|ATM)\b/);
  });

  it('an input the service could not read says so and is counted apart', () => {
    const d = decision(55, 'NEUTRAL', [comp('pcr_oi', 0, 13.5, {status: 'MISSING', vote: null, reason: 'no chain'}), comp('option_trend', -1, 15.4)]);
    const inputs = meterInputs(d.data);
    expect(inputs[0]).toMatchObject({vote: 'not read', reason: 'no chain'});
    expect(agreementText(inputs)).toBe('1 down · 1 not read');
  });

  it("places the service's score on the scale and keeps the service's own word (never re-derived)", () => {
    const m = directionMeter('FINNIFTY', BULL);
    expect(m).toMatchObject({name: 'Fin NIFTY', score: 79.8, at: 79.8, word: 'Leans up', tone: 'bull', lean: 'up', cuts: {up: 60, down: 40}});
    expect(m.time).toMatch(/^\d\d:\d\d$/);
    // the word follows the served direction even where the score alone would say otherwise
    expect(directionMeter('NIFTY', decision(62, 'NEUTRAL', [])).word).toBe('Neutral');
    expect(directionMeter('NIFTY', decision(31, 'BEARISH', [])).tone).toBe('bear');
    expect(directionMeter('NIFTY', decision(140, 'BULLISH', [])).at).toBe(100);
  });

  it('a failed, loading or empty read shows no marker and says why', () => {
    expect(directionMeter('BANKNIFTY', {data: null, error: 'HTTP 503', loading: false})).toMatchObject({name: 'Bank NIFTY', at: null, word: 'No reading', reason: 'not read: HTTP 503'});
    expect(directionMeter('NIFTY', {data: null, error: '', loading: true})).toMatchObject({at: null, word: 'Loading'});
    expect(directionMeter('NIFTY', {data: {direction: 'BULLISH'}, error: '', loading: false})).toMatchObject({at: null, word: 'No reading'});
  });

  it('one meter per index, in the picker order', () => {
    // T-3799: every index with a recorded chain of the one list (lib/indices.js), not a hard-coded four
    expect(METER_INDICES).toEqual(CHAIN_INDEX_LIST.map(i => i.symbol));
    expect(METER_INDICES).toEqual(expect.arrayContaining(['NIFTY', 'BANKNIFTY', 'FINNIFTY', 'MIDCPNIFTY', 'SENSEX', 'BANKEX']));
    expect(directionMeters({FINNIFTY: BULL}).slice(0, 4).map(m => [m.symbol, m.word])).toEqual([
      ['NIFTY', 'Loading'], ['BANKNIFTY', 'Loading'], ['FINNIFTY', 'Leans up'], ['MIDCPNIFTY', 'Loading']]);
    expect(directionMeters({FINNIFTY: BULL})).toHaveLength(METER_INDICES.length);
  });
});

describe('T-996 Direction by index card', () => {
  const meters = directionMeters({NIFTY: decision(48.1, 'NEUTRAL', []), BANKNIFTY: decision(31, 'BEARISH', [comp('option_trend', -1, 15.4)]),
    FINNIFTY: BULL, MIDCPNIFTY: {data: null, error: 'HTTP 503', loading: false}});

  it('the face: each index with its word, a marker at its score, and the untested label', () => {
    const html = renderToStaticMarkup(<DirectionMeters meters={meters} />);
    const face = text(html);
    expect(face).toMatch(/NIFTY 50 Neutral/);
    expect(face).toMatch(/Bank NIFTY Leans down/);
    expect(face).toMatch(/Fin NIFTY Leans up .*4 up · 1 down · 1 neutral/);
    expect(face).toMatch(/Midcap NIFTY No reading not read: HTTP 503/);
    expect(face).toMatch(/Information only: not yet tested on past data/);
    expect(html).toContain('left:79.8%');
    expect((html.match(/data-lean="/g) || []).length).toBe(METER_INDICES.length);   // T-3799: one per index of the list
  });

  it("the drawer: every input's vote and the served cut-offs", () => {
    const body = text(renderToStaticMarkup(<DirectionDetail meters={meters} />));
    expect(body).toMatch(/Fin NIFTY : Leans up, score 79.8 of 100/);
    expect(body).toMatch(/leans up at 60 or more, down at 40 or less/);
    expect(body).toMatch(/Option writers near the price: up/);
    expect(body).toMatch(/no primary source/);
  });

  it('the Options page draws the card, information only, when the four reads are passed', () => {
    const base = {symbol: 'NIFTY', symbols: ['NIFTY', 'BANKNIFTY'], pair: 'NIFTY_BANKNIFTY', q: 'q1', strike: null,
      ui: {bandWhy: '', aWhy: false, term: '', tour: 0, learn: false}, now: F.NOW, actions: new Proxy({}, {get: () => () => {}}),
      renderers: FIXTURE_RENDERERS, staleAfter: F.CONTEXT_CONFIG.stale_after_seconds, placed: true};
    const card = optionsScreen({...base, data: {...SCREEN_DATA, direction: {FINNIFTY: BULL}}}).cards.find(c => c.id === 'direction');
    expect(card).toMatchObject({title: 'Direction by index', urgency: 'info'});
    expect(text(renderToStaticMarkup(<>{card.body}</>))).toMatch(/Fin NIFTY Leans up/);
    expect(optionsScreen({...base, data: SCREEN_DATA}).cards.some(c => c.id === 'direction')).toBe(false);
  });
});
