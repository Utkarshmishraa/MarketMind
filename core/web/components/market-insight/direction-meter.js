// T-996 (owner 17 Oct 2026, "our own and verified and tested ... make sure how it helps us"): the direction meter per
// index, a down / neutral / up scale for each of the four indices, from the rule decision the market-data service already
// serves (GET signals/decision/<index>: its score 0-100, its direction word and the inputs it voted with). The service
// decides the score, the word and every vote (one computation, insight_data); this file only places the score on a scale
// and words which inputs agree. The scale is NOT tested on past data (no replay study yet, T-831): it is shown as
// information only, says so on its face, and nothing here gates, approves, sizes or orders anything.
import {CODES, plainText} from '@/lib/plain-words';
import {istClock} from '@/lib/ist-format';
import {SYMBOLS} from './lib/labels';
import {indexName} from '@/lib/indices';
import {NOT_RECORDED} from './lib/index-list';

const num = v => (typeof v === 'number' && Number.isFinite(v) ? v : null);
const list = v => (Array.isArray(v) ? v : []);

/** The indices the meter shows while the shared index list is unread, in the page's picker order. */
export const METER_INDICES = SYMBOLS;
/** Always on the card: the scale has no measured edge. */
export const METER_NOTE = `Information only: ${CODES.UNCALIBRATED}. A strong reading is not shown to predict the next move.`;

/** The 0-100 direction score in words, always with "untested" beside it (no replay or live record backs it). */
export const SCORE_UNTESTED = 'Untested';
export const scoreWords = (score, time = '') => `score ${score} of 100 (50 = neutral)${time ? ` at ${time}` : ''}, untested`;

/** the service's direction word -> the meter's word and tone */
const WORD = Object.freeze({
  BULLISH: {word: 'Leans up', tone: 'bull', lean: 'up'},
  BEARISH: {word: 'Leans down', tone: 'bear', lean: 'down'},
  NEUTRAL: {word: 'Neutral', tone: 'neutral', lean: 'neutral'},
});

// the voted inputs in plain words (the service's ids; an input it adds later shows its own label in words)
const INPUT_WORDS = Object.freeze({
  pcr_oi: 'Puts vs calls held near the price',
  pcr_volume: 'Puts vs calls traded near the price',
  writer_pressure: 'Option writers near the price',
  underlying_alphatrend: 'Index trend',
  underlying_trenddir: 'Index trend direction',
  option_trend: 'Near-price option trend',
});
const VOTE = Object.freeze({1: 'up', [-1]: 'down', 0: 'neutral'});

/** The inputs the service voted with (weight above 0), each with its vote in words; an input not read says so. */
export function meterInputs(body) {
  return list(body?.components)
    .filter(c => num(c?.weight_pct) !== null && c.weight_pct > 0)
    .map(c => {
      const read = String(c.status || '').toUpperCase() === 'OK' && num(c.vote) !== null;
      return {id: c.id, label: INPUT_WORDS[c.id] || plainText(c.label || c.id),
        vote: read ? VOTE[Math.sign(c.vote)] : 'not read', reason: read ? '' : plainText(c.reason || 'no reading')};
    });
}

/** "2 up · 1 down · 3 neutral" (and "1 not read"), the agreement in a few words. */
export function agreementText(inputs) {
  const count = v => inputs.filter(i => i.vote === v).length;
  const parts = [['up', count('up')], ['down', count('down')], ['neutral', count('neutral')], ['not read', count('not read')]]
    .filter(([, n]) => n > 0).map(([w, n]) => `${n} ${w}`);
  return parts.length ? parts.join(' · ') : 'no inputs read';
}

/**
 * One index's meter from its decision read ({data, error, loading}). Its score places the marker (0 = down, 100 = up);
 * the word is the service's own direction; a read that failed, is loading or carries no score shows no marker.
 */
export function directionMeter(symbol, read) {
  const name = indexName(symbol);
  const body = read?.data || null;
  const score = num(body?.confluence_score);
  if (!body || score === null || !WORD[body.direction]) {
    const reason = read?.error ? `not read: ${plainText(String(read.error))}`
      : read?.loading || !read ? 'loading' : 'no reading yet';
    return {symbol, name, score: null, at: null, word: read?.loading || !read ? 'Loading' : 'No reading', tone: 'neutral',
      lean: null, inputs: [], agreement: '', reason, asOf: null};
  }
  const inputs = meterInputs(body);
  const at = Math.min(100, Math.max(0, score));
  const stamp = body.timestamp || null;
  const cut = body.cutoffs || {};
  // T-3813: one decimal, so 59.6 never reads "60" beside a cut-off of 60 (it said "no clear lean: score 60")
  return {symbol, name, score: Math.round(score * 10) / 10, at, ...WORD[body.direction], inputs, agreement: agreementText(inputs),
    reason: '', asOf: stamp, time: stamp ? istClock(stamp) : '',
    cuts: num(cut.direction_bullish_at_least) !== null && num(cut.direction_bearish_at_most) !== null
      ? {up: cut.direction_bullish_at_least, down: cut.direction_bearish_at_most} : null};
}

/** The meters in the picker's order (`reads`: the decision read per index). Owner 16 Nov 2026: `indices`, the shared
 *  index list (lib/index-list.js), gives every index a row; one without a recorded option chain says Not recorded (no
 *  read is made for it). While the list is unread every index of the one list (METER_INDICES). */
export function directionMeters(reads = {}, indices = null) {
  if (!indices) return METER_INDICES.map(symbol => directionMeter(symbol, reads[symbol]));
  return indices.map(i => (i.recorded ? {...directionMeter(i.symbol, reads[i.symbol]), name: indexName(i.symbol, i.label)}
    : {symbol: i.symbol, name: indexName(i.symbol, i.label), score: null, at: null, word: NOT_RECORDED, tone: 'neutral', lean: null,
      inputs: [], agreement: '', reason: 'option chain not recorded', asOf: null, recorded: false}));
}
