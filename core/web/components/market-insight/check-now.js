// T-3403 (owner 12 Nov 2026: "the user does not understand the options page at all: what to check and what it means"):
// the "What to check now" card, the first card of the Options page. Four plain sentences, each with its number, answer the
// questions a retail option trader opens the page with: which way is the index leaning, how strong is that, which levels
// matter, and what do options cost to buy now. Pure: no fetch, no React. Every figure is one the page already serves:
// - the lean and its strength: the market-data service's rule decision for this index (direction-meter.js: its score,
//   its word and its input votes) and the near-price position changes (options-model nearPriceLead);
// - puts vs calls, the most crowded put and call strikes, max pain, the straddle premium at the nearest strike: the oi/analytics read;
// - the expiry: lib/market-calendar expiryInfo; the volatility: the option chain's model value (lib/charts ivCardFact).
// No new market rule: no threshold here turns a number into "buy" or "avoid" (nothing is tested on past data yet, and
// D-004 asks for a primary source for any rule). The buying sentence states option arithmetic only: a call and a put
// bought at one strike gain at expiry only when the index ends further from that strike than their combined price.
// Decision support only: nothing here approves, sizes or orders anything.
import { chainWalls } from '@/lib/option-context';
import { expiryWords } from '@/lib/market-calendar';
import { fixed } from '@/lib/ui-core/money.js';
import { numberText } from '@/lib/ui-core/fact-format.js';
import { PCR_ALL_WORDS, STRADDLE_DETAIL, pcrWords } from './options-model';
import { scoreWords } from './direction-meter';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const ptsAway = v => `${numberText(Math.abs(Math.round(v)))} pts`;

/** Always under the four lines: what they are and are not. */
export const CHECK_NOTE = 'Plain reading of the figures below. The direction score is untested. Not advice.';

/** The lean sentence: the service's direction word and score for this index, or (without it) the near-price lean. */
function leanLine(name, meter, near) {
  if (meter && meter.score !== null && meter.lean) {
    const head = meter.lean === 'neutral' ? `${name} has no clear lean` : `${name} leans ${meter.lean}`;
    // T-3813: the score's cut-offs beside it, and that the near-price signals are one of its inputs
    const cuts = meter.cuts ? `it leans up at ${meter.cuts.up} or more, down at ${meter.cuts.down} or less; ` : '';
    return { lean: meter.lean, text: `${head}: direction ${scoreWords(meter.score)}; ${cuts}its inputs, the near-price signals among them, vote ${meter.agreement}.` };
  }
  if (near?.lean) {
    const lean = near.lean === 'mixed' ? 'neutral' : near.lean;
    return { lean, text: lean === 'neutral' ? `${name} has no clear lean near the price; the direction score is not read yet.`
      : `${name} leans ${lean} near the price; the direction score is not read yet.` };
  }
  return { lean: null, text: `${name}: no direction reading yet (the direction score and the near-price positions are not read).` };
}

/** The strength sentence: do the near-price position changes agree with the lean, and puts vs calls (all recorded strikes). */
function strengthLine(lean, meter, near, pcr) {
  const parts = [];
  const scored = meter && meter.score !== null && meter.lean;
  if (near?.lean && scored) {
    const nearLean = near.lean === 'mixed' ? 'neutral' : near.lean;
    if (nearLean === 'neutral') parts.push('New positions near the price show no clear lean');
    else if (nearLean === lean) parts.push(`New positions near the price agree (they lean ${nearLean})`);
    else if (lean === 'neutral') parts.push(`New positions near the price lean ${nearLean}`);
    else parts.push(`New positions near the price lean ${nearLean}, against the score`);
  } else if (!near?.lean) parts.push('Near-price positions not read yet');
  if (isNum(pcr)) parts.push(`puts vs calls ${fixed(pcr, 2)} over ${PCR_ALL_WORDS} (${pcrWords(pcr) === 'even' ? 'even' : `${pcrWords(pcr)} open`})`);
  if (!parts.length) return null;
  const text = parts.join('; ');
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
}

/** The levels sentence: the most crowded call and put strikes with their distance from the index, and max pain. */
function levelsLine(oi, spot) {
  const w = chainWalls(oi);
  const away = k => (isNum(spot) ? ` (${ptsAway(k - spot)} ${k - spot >= 0 ? 'up' : 'down'})` : '');
  const parts = [];
  if (w.call) parts.push(`most calls open at ${numberText(w.call.strike)}${away(w.call.strike)}`);
  if (w.put) parts.push(`most puts at ${numberText(w.put.strike)}${away(w.put.strike)}`);
  if (isNum(oi?.max_pain)) parts.push(`max pain ${numberText(oi.max_pain)}`);
  if (!parts.length) return 'The option positions are not read yet.';
  const text = parts.join(', ');
  return `${text[0].toUpperCase()}${text.slice(1)}. Crowded strikes, not proven price barriers.`;
}

/** The buying sentence: the expiry, the straddle premium at the nearest strike (call + put price at the nearest strike, so the approximate
 *  breakeven distance at expiry before costs, not a forecast move) and the volatility (arithmetic, no verdict). */
function buyingLine(oi, expiry, iv) {
  const st = oi?.straddle || {};
  const vol = iv ? ` (volatility ${iv})` : '';
  const when = expiry?.isExpiryDay ? 'Expiry today: option prices and volatility are unstable with under 1 day left'
    : expiryWords(expiry) || 'Expiry not read yet';
  if (!isNum(st.combined_premium)) return `${when}; the straddle premium at the nearest strike is not in this read yet.`;
  const at = isNum(st.atm_strike) ? ` at ${numberText(st.atm_strike)}` : '';
  return `${when}. Straddle premium at the nearest strike · ${fixed(st.combined_premium, 1)} pts${vol}: ${STRADDLE_DETAIL}; a call and a put bought${at} together gain at expiry only beyond that.`;
}

/**
 * The "What to check now" card's lines. `name`: the index's plain name; `meter`: direction-meter.js directionMeter() of
 * this index (or null); `near`: options-model nearPriceLead() (or null); `oi`: the oi/analytics body; `spot`: the index
 * price (null while frozen); `expiry`: expiryInfo(); `iv`: the chain's model volatility text ("15.7%") or ''; `closed`:
 * the market is closed (the readings are the last session's).
 * -> {lean: 'up' | 'down' | 'neutral' | null, lines: [{id, label, text}], note}
 */
export function checkNow({ name, meter = null, near = null, oi = null, spot = null, expiry = null, iv = '', closed = false }) {
  const lean = leanLine(name, meter, near);
  const strength = strengthLine(lean.lean, meter, near, oi?.pcr);
  const lines = [
    { id: 'lean', label: 'Lean', text: lean.text },
    strength ? { id: 'strength', label: 'Strength', text: strength } : null,
    { id: 'levels', label: 'Levels', text: levelsLine(oi, spot) },
    { id: 'buying', label: 'Buying options', text: buyingLine(oi, expiry, iv) },
  ].filter(Boolean);
  return { lean: lean.lean, lines, note: closed ? `Market closed: the last session's readings. ${CHECK_NOTE}` : CHECK_NOTE };
}
