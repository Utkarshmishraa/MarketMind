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
import { numberText } from '@/lib/ui-core/fact-format';
import { NOT_TRADED, PCR_ALL_WORDS, STRADDLE_DETAIL, pcrWords, untradedNearPrice } from './options-model';
import { scoreWords } from './direction-meter';
import { istClock } from '@/lib/ist-format';

const isNum = v => typeof v === 'number' && Number.isFinite(v);
const ptsAway = v => `${numberText(Math.abs(Math.round(v)))} pts`;

/** Always under the four lines: what they are and are not. */
export const CHECK_NOTE = 'Plain reading of the figures below. The direction score is untested. Not advice.';

/** The lean sentence: the service's direction word and score for this index, or (without it) the near-price lean. */
function leanLine(name, meter, near) {
  if (meter && meter.score !== null && meter.lean) {
    const head = meter.lean === 'neutral' ? `${name} has no clear lean` : `${name} leans ${meter.lean}`;
    // T-3813: the score's cut-offs beside it, and that the near-price signals are one of its inputs
    const cuts = meter.cuts ? `up needs ${meter.cuts.up} or more, down ${meter.cuts.down} or less; ` : '';
    return { lean: meter.lean, text: `${head}: direction ${scoreWords(meter.score)}; ${cuts}its inputs, the near-price signals among them, vote ${meter.agreement}.` };
  }
  if (near?.lean) {
    const lean = near.lean === 'mixed' ? 'neutral' : near.lean;
    return { lean, text: lean === 'neutral' ? `${name} has no clear lean near the price; the direction score is not read yet.`
      : `${name} leans ${lean} near the price; the direction score is not read yet.` };
  }
  return { lean: null, text: `${name}: no direction reading yet (the direction score and the near-price positions are not read).` };
}

/** The strength sentence: do the near-price position changes agree with the lean, and puts vs calls (all recorded strikes).
 *  One verdict on the page (owner 9 Dec 2026): this line never names a second direction. */
function strengthLine(lean, meter, near, pcr) {
  const parts = [];
  const scored = meter && meter.score !== null && meter.lean;
  if (near?.lean && scored) {
    const nearLean = near.lean === 'mixed' ? 'neutral' : near.lean;
    if (nearLean === lean) parts.push('New positions near the price agree');
    else if (lean === 'neutral') parts.push('New positions near the price are not enough to change this');
    else if (nearLean === 'neutral') parts.push('New positions near the price do not confirm it');
    else parts.push('Weak: new positions near the price do not agree');
  } else if (!near?.lean) parts.push('Near-price positions not read yet');
  if (isNum(pcr)) parts.push(`puts vs calls ${fixed(pcr, 2)} over ${PCR_ALL_WORDS} (${pcrWords(pcr) === 'even' ? 'even' : `${pcrWords(pcr)} open`})`);
  if (!parts.length) return null;
  const text = parts.join('; ');
  return `${text[0].toUpperCase()}${text.slice(1)}.`;
}

/**
 * The levels sentence. T-4052 (owner 17 Nov 2026: 'Levels ? make no sense either make it more informative on what to do
 * else remove it'): which two strikes to watch and how far each is, as of when, and what a close beyond each means for
 * the options open there. The two strikes are the most crowded call and put strikes of the served option positions
 * (oi/analytics walls); the payoff words are option arithmetic (a call is worth something at expiry only above its strike,
 * a put only below), not a forecast. Crowded strikes are not tested as price barriers, and the line says so.
 */
function levelsLine(oi, spot) {
  const w = chainWalls(oi);
  if (!w.call && !w.put) return 'The option positions are not read yet.';
  const at = istClock(oi?.timestamp);
  const where = k => (isNum(spot) ? `, ${ptsAway(k - spot)} ${k >= spot ? 'above' : 'below'}` : '');
  // T-4229 (live 19 Nov, NIFTY FPI 150: both walls at 1570): one strike with the most calls and the most puts is said once
  const watch = w.call && w.put && w.call.strike === w.put.strike ? `${numberText(w.call.strike)} (most calls and most puts${where(w.call.strike)})`
    : [w.call ? `${numberText(w.call.strike)} (most calls${where(w.call.strike)})` : '',
      w.put ? `${numberText(w.put.strike)} (most puts${where(w.put.strike)})` : ''].filter(Boolean).join(' and ');
  const pays = [w.call ? `a close above ${numberText(w.call.strike)} puts the calls open there in the money` : '',
    w.put ? `a close below ${numberText(w.put.strike)} puts the puts open there in the money` : ''].filter(Boolean).join('; ');
  const pain = isNum(oi?.max_pain) ? ` Max pain ${numberText(oi.max_pain)}.` : '';
  return `Watch ${watch}${at ? `, as of ${at} IST` : ''}; at expiry ${pays}.${pain} Crowded strikes, not tested as price barriers.`;
}

/** The buying sentence: the expiry, the straddle premium at the nearest strike (call + put price at the nearest strike, so the approximate
 *  breakeven distance at expiry before costs, not a forecast move) and the volatility (arithmetic, no verdict). */
const expiryLine = expiry => (expiry?.isExpiryDay ? 'Expiry today: option prices and volatility are unstable with under 1 day left'
  : expiryWords(expiry) || 'Expiry not read yet');
function buyingLine(oi, expiry, iv) {
  const st = oi?.straddle || {};
  const vol = iv ? ` (volatility ${iv})` : '';
  const when = expiryLine(expiry);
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
  // T-4019 (hand-back of 17 Nov 2026: the cards still stated walls on an untraded chain): a chain with no open
  // positions on both sides near the price (options-model untradedNearPrice, the tiles' rule) gives no crowded strike,
  // no puts vs calls and no straddle premium here either: each line says the chain is not traded near the price
  const untraded = untradedNearPrice(oi);
  const strength = strengthLine(lean.lean, meter, near, untraded ? null : oi?.pcr);
  const lines = [
    { id: 'lean', label: 'Lean', text: lean.text },
    strength ? { id: 'strength', label: 'Strength', text: strength } : null,
    { id: 'levels', label: 'Levels', text: untraded ? `${NOT_TRADED}. No crowded strike is stated: it would come from far strikes or old quotes.` : levelsLine(oi, spot) },
    { id: 'buying', label: 'Buying options', text: untraded ? `${expiryLine(expiry)}. No straddle premium is stated: the nearest strike has not traded on both sides.` : buyingLine(oi, expiry, iv) },
  ].filter(Boolean);
  return { lean: lean.lean, lines, note: closed ? `Market closed: the last session's readings. ${CHECK_NOTE}` : CHECK_NOTE };
}
