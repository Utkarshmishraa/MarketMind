// Owner 7 Nov 2026: the Pullback read panel. Old code: no panel, no alert kinds. Mocked bodies, SIMULATED.
import {describe, expect, it} from 'vitest';
import {renderToStaticMarkup} from 'react-dom/server';
import {PullbackView, answerWords, factRows, futuresOiChips, modelWords, verdictWords} from '../components/trades/PullbackRead.jsx';
import alertsFx from '../lib/desk-logic/alerts-fx.js';

const FACTS = {
  clock_and_line: {timeframe: '15m', line: 3233, underlying_now: 3240, distance_atr: 0.2, other_timeframe: {timeframe: '5m', line: 3250}},
  candle: {at_ist: '11:30', close: 3240, low: 3225, closed_back_over_line: true},
  volume_on_dip: {ratio_to_prior: 0.6, source: 'traded'}, depth_under_line: {atr: 0.2},
  nifty: {trend_same_way: true, above_its_line: true}, sector: {available: true, name: 'Capital Goods', source: 'NSE NIFTY 500 constituent list (industry)'},
  daily_trend: {same_way: true}, weekly_trend: {available: false, why: 'weekly candles not held'},
  futures_oi: {available: false, why: 'not held'},
  premium_change: {since_entry: -20, price: -17, decay: -2, iv: -1, basis: 'modelled at the entry IV'},
  time_left: {clock_ist: '11:40', session_minutes_left: 230, sessions_to_expiry: 16},
  own_record: {trade_type: 'OPTION CE bought', won: 3, closed: 10, days: 60, net_rupees: -1200},
  book: {open_legs: 8, open_rupees: 287000, delta_rupees: 9000000, legs_without_delta: 0},
  gift: {available: false, why: 'the market is open, so GIFT is not read'},
  proves_it_wrong: {failure_level: 3213, words: 'A 15m close below 3,213.00'},
};
const body = read => ({limit_seconds: 120, note: 'Read of the facts by AI.', tested_record: 'Tested record: no better than random.',
  reads: read ? [{read_id: 'r1', timeframe: '15m', at: '2026-11-09T06:10:00+00:00', facts: FACTS, record_line: 'AI record: no record yet', ...read}] : []});
const html = read => renderToStaticMarkup(<PullbackView body={body(read)} />);

describe('Pullback read panel', () => {
  // T-3623. Old code: the headline was the AI's own call; no verdict, no verdict record, no hallucination count.
  it('T-3623: the verdict by numbers leads, labelled with its source; the AI call is shown apart and scored', () => {
    const verdict = {read: 'FAILING', source: 'numeric model', label: 'MODEL', words: 'Numeric model, not AI: 31 % hold the failure level the rest of today (every touch 29 %), so FAILING'};
    const out = html({state: 'READY', read: 'FAILING', ai_read: 'HOLDING', confidence: 'high', verdict, why: [],
      record_line: "AI right 17 of 36; saying 'fails' every time: 19 of 36, same day",
      verdict_record_line: "Verdict record: Numeric model right 20 of 30; saying 'fails' every time: 19 of 30, same day",
      hallucination_line: 'Hallucinations: 2 of 40 AI answers stated a figure or fact not in the evidence'});
    expect(out).toContain('FAILING by the numeric model');
    expect(out).toContain(verdict.words);
    expect(out).toContain('own call, scored apart');
    expect(out).toContain('HOLDING, high confidence');
    expect(out).toContain('AI right 17 of 36; saying &#x27;fails&#x27; every time: 19 of 36');
    expect(out).toContain('Numeric model right 20 of 30');
    expect(out).toContain('Hallucinations: 2 of 40');
    expect(out.indexOf('by the numeric model')).toBeLessThan(out.indexOf('own call'));
    expect(verdictWords(null)).toBe(null);
    expect(answerWords({state: 'PENDING', verdict}, 120)).toBe('AI explanation coming, up to 120 s');
  });

  it('T-3207: the numeric model line is labelled not AI, with its measured range and the base rate, before the AI answer', () => {
    const model_read = {label: 'MODEL', held_day: {probability: 0.412, range: [0.414, 0.424], base_rate: 0.295}, held_second: {probability: 0.13, range: [0.12, 0.13], base_rate: 0.107}};
    const out = html({state: 'PENDING', model_read, model_record_line: 'Model record: no record yet'});
    expect(out).toContain('Numeric model, not AI: 41% hold the failure level the rest of today (such reads held 41% to 42%; every touch 30%)');
    expect(out).toContain('13% hold it two more sessions');
    expect(out).toContain('Model record: no record yet');
    expect(out).toContain('AI read coming');
    expect(html({state: 'PENDING'})).not.toContain('Numeric model');
    expect(modelWords(null)).toBe(null);
  });

  it('shows the rule facts, the failure level, the record and the tested record while the answer is coming', () => {
    const out = html({state: 'PENDING'});
    expect(out).toContain('AI read coming, up to 120 s');
    expect(out).toContain('A 15m close below 3,213.00');
    expect(out).toContain('AI record: no record yet');
    expect(out).toContain('Tested record: no better than random.');
    expect(out).toContain('closed back over the line');
  });

  it('a failed read says so and the facts stand', () => {
    const out = html({state: 'NOT_AVAILABLE', reason: 'AI read not available'});
    expect(out).toContain('AI read not available');
    expect(out).toContain('A 15m close below 3,213.00');
    expect(out).toContain('NIFTY');
  });

  it('a rejected read says why and shows no read', () => {
    const out = html({state: 'REJECTED', reason: 'AI read rejected: this line cites no fact'});
    expect(out).toContain('AI read rejected: this line cites no fact');
    expect(out).not.toContain('HOLDING');
  });

  it('a read names its provider, its lines and the bad record as it is', () => {
    const out = html({state: 'READY', read: 'FAILING', confidence: 'low', provider: 'local', model: 'qwen3:8b', seconds: 8.2,
      why: [{text: 'The candle did not close back.', cites: ['candle']}], record_line: 'AI record: 2 of 20 right, same day. Line held 15 of 20 anyway'});
    expect(out).toContain('FAILING, low confidence');
    expect(out).toContain('AI: local (qwen3:8b), 8 s');
    expect(out).toContain('The candle did not close back.');
    expect(out).toContain('AI record: 2 of 20 right');
  });

  // T-4295. Old code: a card whose AI record is below always saying 'fails' showed no warning beside the AI label.
  it('T-4295: the AI label carries "measured worse than a coin" only while its record is below always saying fails', () => {
    const worse = html({state: 'READY', read: 'FAILING', confidence: 'low', why: [], record_line: "AI right 17 of 36; saying 'fails' every time: 19 of 36, same day"});
    expect(worse).toContain('measured worse than a coin');
    const better = html({state: 'READY', read: 'FAILING', confidence: 'low', why: [], record_line: "AI right 25 of 36; saying 'fails' every time: 19 of 36, same day"});
    expect(better).not.toContain('measured worse than a coin');
    expect(html({state: 'READY', read: 'FAILING', confidence: 'low', why: []})).not.toContain('measured worse than a coin');
  });

  it('an add suggestion carries its arithmetic, the cap label and the averaging words', () => {
    const out = html({state: 'READY', read: 'HOLDING', confidence: 'low', why: [],
      add: {words: 'You could add 1 lot. This averages a losing option: new average 93.33.', cap_lots: 1, cap_label: 'UNCALIBRATED'}});
    expect(out).toContain('You could add 1 lot. This averages a losing option');
    expect(out).toContain('Cap 1 lot, UNCALIBRATED');
  });

  it('a position at a loss gets the averaging line and no lot cap (old code: "Cap 0 lots")', () => {
    const out = html({state: 'READY', read: 'HOLDING', confidence: 'low', why: [],
      add: {words: 'This lowers the average of a position at a loss.', cap_lots: 0, cap_label: 'UNCALIBRATED'}});
    expect(out).toContain('This lowers the average of a position at a loss.');
    expect(out).not.toContain('Cap 0');
  });

  it('a fact not held says why, never a softer read', () => {
    const rows = Object.fromEntries(factRows(FACTS));
    expect(rows['Futures open interest']).toBe('not available: not held');
    expect(rows['Sector']).toBe('Capital Goods');   // T-3204: held (old code: the sector was never shown)
    expect(rows['Day and week']).toBe('Day: your way. Week: not available: weekly candles not held');
    expect(rows['Premium since entry']).toContain('price −17.00, decay −2.00, IV −1.00');   // the one shared signed format (lib/ui-core/money.js)
  });

  it('T-3339: held futures OI shows OI now, its 30-min change, the future move and the against-the-leg warning (old code: empty)', () => {
    const futures_oi = {available: true, contract: 'LT25NOVFUT', oi: 1250000, at_ist: '11:40', source: 'collector stream',
      change: {since_ist: '11:10', oi: 50000, pct: 4.17, future_price_pct: -0.62}, price_against_leg_with_oi_rising: true};
    const out = renderToStaticMarkup(<PullbackView body={{...body({state: 'PENDING'}), reads: [{...body({state: 'PENDING'}).reads[0], facts: {...FACTS, futures_oi}}]}} />);
    expect(out).toContain('data-testid="pullback-futures-oi"');
    expect(out).toContain('OI 12,50,000 at 11:40');
    expect(out).toContain('OI +4.2% since 11:10');
    expect(out).toContain('future −0.62%');
    expect(out).toMatch(/data-tone="crit"[^>]*>price against your leg while OI rose/);
    const withLeg = futuresOiChips({...futures_oi, change: {...futures_oi.change, future_price_pct: 0.5}, price_against_leg_with_oi_rising: false});
    expect(withLeg.chips.map(c => c.key)).toEqual(['oi', 'change', 'price']);
    expect(withLeg.chips[1].tone).toBe('ok');
    expect(withLeg.reason).toBe(null);
    const one = futuresOiChips({available: true, oi: 900, at_ist: '09:16', change: {available: false, why: 'one reading so far this session'}});
    expect(one.chips.map(c => c.text)).toEqual(['OI 900 at 09:16']);
    expect(one.reason).toBe('30-min change: one reading so far this session');
  });

  it('earlier reads each show their IST time', () => {
    const b = body({state: 'READY', read: 'HOLDING', confidence: 'low', why: []});
    b.reads.push({read_id: 'r0', timeframe: '5m', at: '2026-11-09T05:40:00+00:00', state: 'NOT_AVAILABLE'});
    expect(renderToStaticMarkup(<PullbackView body={b} />)).toMatch(/>11:10<\/span>.*>5m: AI read not available</);
  });

  it('no read yet says when one starts', () => {
    expect(html(null)).toContain('No read yet');
    expect(answerWords({state: 'NOT_AVAILABLE'}, 120)).toBe('AI read not available');
  });

  it('every pullback alert kind has one effect, and it is not a stop siren', () => {
    const {alert_types: types, events} = alertsFx.CONFIG;
    for (const kind of ['PULLBACK_READ', 'PULLBACK_HOLDING', 'PULLBACK_FAILING', 'PULLBACK_UNCLEAR']) expect(types[kind]).toBe('PULLBACK_READ');
    expect(events.PULLBACK_READ.sound).toBe('consider');
    expect(events.PULLBACK_READ.stopRelated).toBeFalsy();
  });
});
