// T-3403 (owner 12 Nov 2026: "the user does not understand the options page at all: what to check and what it means"):
// the Options page's own words, one place:
// - CARD_MEANINGS: per card, the one "what this means for you" line under its title (`meaning`, on the face) and the
//   longer explanation behind its detail (`help`: the top of the card's drawer and the page's card guide). T-3268: every
//   on-screen string stays under 100 characters.
// - the jargon helper: the option terms a card face may say (FACE_TERMS), and which of them each card explains because
//   it is the first card, in the page's reading order, to say them (firstUses). The explanation itself is the one
//   glossary's `short` line (lib/glossary.ts), so a term is worded in one place.
// Pure: no fetch, no React. Words only: nothing here is counted by a gate, an approval or a size.
import { glossaryEntry } from '@/lib/glossary';

export const CARD_MEANINGS = Object.freeze({
  check: {
    meaning: 'Start here: the lean, its strength, the levels that matter and what options cost now.',
    help: 'Four lines from this page’s own figures; each card below holds one of them. Untested.',
  },
  ladder: {
    meaning: 'Where the most contracts are open: the longest bars are the crowded strikes.',
    help: 'Calls left, puts right, in lakh units. ▸ nearest strike, ◇ max pain, dashed line the price.',
  },
  change: {
    meaning: 'Are traders adding or closing calls and puts near the price today?',
    help: 'Change in open calls and puts at the 5 strikes near the price since the first snapshot.',
  },
  signals: {
    meaning: 'What traders are doing at the strikes near the price; one input of the direction score.',
    help: 'Calls bought or puts written fit a rise; puts bought or calls written fit a fall. Untested.',
  },
  direction: {
    meaning: 'Each index’s direction score (as in What to check now): information only, untested.',
    help: 'Score 0 (down) to 100 (up), 50 neutral, and how its inputs vote. No measured edge yet.',
  },
  means: {
    meaning: 'How far the index can move before it reaches the most crowded strikes.',
    help: 'Points up to the most-calls strike and down to the most-puts strike. Not proven levels.',
  },
  iv: {
    meaning: 'What one option costs now and how big a move its price assumes.',
    help: 'Last traded price per unit and per lot, and the model volatility. Higher means dearer.',
  },
  find: {
    meaning: 'Look up a stock or an option contract and open it on Charts.',
    help: 'Type a contract, e.g. NIFTY Nov 23000 Call. The buttons open the chain and option charts.',
  },
  nolive: {
    meaning: 'Nothing on this page is current right now.',
    help: 'Demo data is withheld in market hours; the page fills when a read arrives.',
  },
  ideas: {
    meaning: 'How MarketMind’s past ideas on this symbol ended: paper results, not your trades.',
    help: 'Newest first, with the targets reached and the gain or loss booked on paper.',
  },
  ask: {
    meaning: 'Ask about this symbol; answers use only the facts shown.',
    help: 'Opens the Ask panel; each answer is labelled with its provider.',
  },
});

/** The option terms a card face may say, in the order they are explained (ids of lib/glossary.ts entries). */
export const FACE_TERMS = Object.freeze([
  { id: 'direction', rx: /\bdirection score\b/i },
  { id: 'pcr', rx: /\bputs vs calls\b/i },
  { id: 'oi', rx: /\bpositions\b/i },
  { id: 'wall', rx: /\bmost (?:calls|puts|call positions|put positions|open)\b/i },
  { id: 'maxpain', rx: /\bmax pain\b/i },
  { id: 'atm', rx: /\bnearest strike\b/i },
  { id: 'straddle', rx: /\bstraddle premium\b|\bexpected move\b/i },
  { id: 'iv', rx: /\bvolatility\b/i },
  { id: 'written', rx: /\bwritten\b|\bwriters?\b/i },
  { id: 'lot', rx: /\blots?\b/i },
]);

/** The term ids a text says, in the order they first appear in it. */
export function termsIn(text) {
  const t = String(text || '');
  return FACE_TERMS.map(term => ({ id: term.id, at: t.search(term.rx) })).filter(x => x.at >= 0)
    .sort((a, b) => a.at - b.at).map(x => x.id);
}

/** The one plain line of a term (its glossary entry's `short`); null for an unknown term. */
export const termLine = id => glossaryEntry(id)?.short || null;

/**
 * Which terms each card explains: a term is explained on the first card (in the reading order given) whose face says
 * it, and never again. `cards`: [{id, faceText}] in the page's order. -> {cardId: [termId]}.
 */
export function firstUses(cards = []) {
  const seen = new Set();
  const out = {};
  for (const card of cards) {
    const fresh = termsIn(card.faceText).filter(id => !seen.has(id) && termLine(id));
    fresh.forEach(id => seen.add(id));
    if (fresh.length) out[card.id] = fresh;
  }
  return out;
}

/**
 * UI WP-2 (spec OC1, owner review 16 Nov: "OI change: LOADING (previous-session OI is being fetched)" stood all
 * evening): the OI change state in plain words, from the served `oi_change_status` (core/market_data/chain.py) and the
 * page's session answer. Off-market the change is measured only in session, so it is "not recorded" with the close's
 * OI shown, never a loading word; in session it waits for the last session's OI. Null when the change is ready.
 */
export function oiChangeWords(status, session) {
  if (!status || status === 'READY') return null;
  // T-3813 (17 Nov 2026: "OI change: not recorded off-market · open interest closed · as of close"): one plain line
  if (!session?.is_market_open) return { text: 'Change in open interest: shown from the open; these are the last session’s figures', tone: 'info' };
  return { text: 'OI change: waiting for the last session’s open interest', tone: 'watch' };
}
