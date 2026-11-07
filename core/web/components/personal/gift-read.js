// T-3217 (owner 7 Nov 2026: "not seeing any prediction based on GIFT Nifty on trades page"): the words of the Tracker's
// GIFT NIFTY read of the next open (trades/gift_read.py: the side, with / against per leg, the held-back record, the
// GIFT quote's time). Every figure and every with / against is the server's; this only says it, with the time in IST.
// A read that is missing, stale or for an open that has passed says so plainly and shows no direction (fail closed).
import {istDate, istStamp} from '@/lib/ist-format';
import {signedNumber} from '@/lib/ui-core/money.js';

export const GIFT_READ_LABEL = 'PLANNING READ';
const LEAN = {UP: 'higher', DOWN: 'lower'};
const EFFECT = {WITH: 'with you', AGAINST: 'against you', NO_LEAN: 'no lean'};

const openOf = g => (g?.target_session ? `the ${istDate(g.target_session)} open` : 'the next open');

/** The book's line: {state, text, record, note} or null when the Tracker sent no read. */
export function giftBookText(g) {
  if (!g || typeof g !== 'object') return null;
  if (g.state !== 'READ') {
    const last = g.last_quote_at ? ` Last GIFT NIFTY quote ${istStamp(g.last_quote_at)}.` : '';
    return {state: 'NOT_AVAILABLE', text: `GIFT NIFTY read for ${openOf(g)}: not available (${g.reason || 'no read'}). No direction is shown.${last}`,
      record: null, note: g.note || null};
  }
  const lean = g.side === 'FLAT' ? 'about flat' : `${LEAN[g.side]} (about ${signedNumber(g.gap_pct, 1, '%')})`;
  const asOf = g.as_of ? `, as of ${istStamp(g.as_of)}${g.live ? ' (live GIFT price)' : ''}` : '';
  return {state: 'READ', side: g.side, text: `GIFT NIFTY read for ${openOf(g)}: NIFTY likely opens ${lean}${asOf}.`,
    record: g.record_words || 'No measured record for this read.', note: g.note || null};
}

/** One leg: {effect, short ("GIFT: against you"), text} or null when the leg has no read. */
export function giftLegText(r) {
  if (!r || typeof r !== 'object' || !r.effect) return null;
  return {effect: r.effect, short: r.effect === 'NOT_AVAILABLE' ? 'GIFT: no read' : `GIFT: ${EFFECT[r.effect] || r.effect}`, text: r.words || ''};
}
