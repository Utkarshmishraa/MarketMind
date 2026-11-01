// T-392 teaching layer for Market insight: the 5-step tour, Learn lines and "why these readings?" text; the terms each
// question names are lib/glossary.js entries (T-2551: the one glossary).
// Definitions come from the service's own code and the decisions they cite (options.py, labels.js,
// market_context.yaml, D-002, D-005, T-320, T-372). No threshold is taught as a signal (review must-fix 9): PCR is
// taught with its two readings, build-up as "consistent with", OI concentration with its caveat.

export const TOUR = [
  { target: 'band', text: 'The band: spot and expiry, PCR by named window, the largest OI strikes, build-up counts, the flow agreement index and the data age.' },
  { target: 'questions', text: 'Ask a question instead of hunting through twelve tabs; every old field sits inside one question, labelled "from <old tab>".' },
  { target: 'answer', text: 'Each question opens with a factual answer, its baseline (chain ΔOI vs the previous close; build-up since the first snapshot of the day) and its age.' },
  { target: 'drawers', text: 'Charts are reference only and open on request; numbers answer first. Nothing is loaded for a chart until you open it.' },
  { target: 'desk', text: 'The desk\'s Market context card reads the same Insight data with the same stale limit. Dotted terms and "why?" explain each reading.' },
];

/** Per question: why these readings, the Learn line and the glossary terms. */
export const TEACH = {
  q1: { why: 'The table lists OI per strike from the OI payload with change vs the previous session; the concentrations are the top strike per side with their runner-up over the recorded ATM ±20 window.',
    learn: 'OI shows where contracts are open, not who holds them or where price must turn. Read the margin to the runner-up before trusting a "wall".', terms: ['wall', 'maxpain', 'oi', 'pcr', 'frozen'] },
  q2: { why: 'Each class pairs the price change and the OI change at one strike since the first recorded snapshot of the same day (not vs the previous session), as the Insight service classes it.',
    learn: 'Short build-up = price down with OI up: consistent with new writing, not proof of who traded. One trade can open or close a position for either side, so read the counts on both sides.', terms: ['buildup', 'flow', 'atm'] },
  q3: { why: 'Bid/ask come from Kite market depth in the chain snapshot; the spread is checked against the option-quality limit the desk gate uses (risk.yaml, UNVALIDATED).',
    learn: 'What one lot costs to enter and exit: the spread per lot first, then the premium and the lots traded.', terms: ['spread', 'iv', 'oi'] },
  ref: { why: 'Material kept for comparison, not used in session. The original Insight rules, computed by the Insight data service; scores and every cut-off are UNCALIBRATED and carry no measured edge.',
    learn: 'A rule match is a condition, not a forecast. Read the reason column, not the score.', terms: ['kite', 'rule', 'flow'] },
};
