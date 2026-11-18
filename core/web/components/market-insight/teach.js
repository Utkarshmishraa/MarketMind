// T-392 teaching layer for Options: per question the "why these readings?" line, the Learn line and the glossary
// terms it names (lib/glossary.ts, T-2551). T-2609: the five-step tour is deleted (nothing started it any more and its
// targets were gone) and the words are plain (tests/t2609-options-teach-words.test.js guards them). No threshold is
// taught as a signal; build-up is "fits", never proof; the most crowded strike carries its caveat.

/** Per question: why these readings, the Learn line and the glossary terms. */
export const TEACH = {
  q1: { why: 'Open positions per strike, 20 each side, change since the last session; top strike + runner-up.',
    learn: 'Shows where contracts are open, not who holds them. Check the gap to the runner-up first.', terms: ['wall', 'maxpain', 'oi', 'pcr', 'frozen'] },
  q2: { why: 'Each class pairs price change and position change at one strike since the day’s first snapshot.',
    learn: 'Short build-up = price down, positions up: fits new selling, not proof. Read both sides.', terms: ['buildup', 'written', 'flow', 'atm'] },
  q3: { why: 'Bid and ask from Kite’s market depth; the spread limit is not yet tested on past data.',
    learn: 'What one lot costs to enter and exit: the spread per lot first, then the price and the lots traded.', terms: ['spread', 'iv', 'straddle', 'lot', 'oi'] },
  ref: { why: 'The original option chain rules, kept for comparison only: untested scores, no measured edge.',
    learn: 'A rule match is a condition, not a forecast. Read the reason column, not the score.', terms: ['kite', 'rule', 'direction', 'flow'] },
};
