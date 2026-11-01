// T-392 teaching layer for Options: per question the "why these readings?" line, the Learn line and the glossary
// terms it names (lib/glossary.js, T-2551). T-2609: the five-step tour is deleted (nothing started it any more and its
// targets were gone) and the words are plain (tests/t2609-options-teach-words.test.js guards them). No threshold is
// taught as a signal; build-up is "fits", never proof; the most crowded strike carries its caveat.

/** Per question: why these readings, the Learn line and the glossary terms. */
export const TEACH = {
  q1: { why: 'The table lists the open positions at each strike with their change since the previous session; the most crowded strike on each side is shown with its runner-up, over the 20 strikes either side of the price.',
    learn: 'Open positions show where contracts are open, not who holds them or where the price must turn. Read the gap to the runner-up before trusting the most crowded strike.', terms: ['wall', 'maxpain', 'oi', 'pcr', 'frozen'] },
  q2: { why: 'Each class pairs the price change and the change in open positions at one strike since the day’s first snapshot (not since the previous session), as the market data service classes it.',
    learn: 'Short build-up is the price down with open positions up: it fits new selling, but does not prove who traded. One trade can open or close a position for either side, so read the counts on both sides.', terms: ['buildup', 'flow', 'atm'] },
  q3: { why: 'Bid and ask come from Kite’s market depth in the option chain snapshot; the spread is checked against the option quality limit, which is not yet tested on past data.',
    learn: 'What one lot costs to enter and exit: the spread per lot first, then the price and the lots traded.', terms: ['spread', 'iv', 'oi'] },
  ref: { why: 'Material kept for comparison, not used in the session: the original Options rules, computed by the market data service. Their scores and cut-offs are not calibrated and show no measured edge.',
    learn: 'A rule match is a condition, not a forecast. Read the reason column, not the score.', terms: ['kite', 'rule', 'flow'] },
};
