// T-2642 (owner mandate Part 8.1): THE provenance vocabulary of the web. Exactly six plain labels, the same as the
// server's core/shared/contracts/provenance.py (core/ideas/tests/test_t2642_provenance_lifecycle.py checks the two
// tables are equal). Every older label a server answer or a screen carries (REAL_OPTION / MODELLED / EQUITY, LIVE,
// REPLAY, SIMULATED / DEMO, 'PAPER / SIMULATED', 'REPLAY / SIMULATED', 'TEST / HISTORICAL REPLAY', 'TEST DATA
// (SIMULATED)', ...) is shown through provenanceLabel(raw, context): one label per card or section that shows numbers.
// Context: REAL_OPTION / EQUITY in the backtest are real past prices (REAL HISTORICAL MARKET DATA), on a paper row a
// live idea priced on paper (LIVE-DATA PAPER OUTCOME); LIVE on a market read is REAL LIVE MARKET DATA. An unknown label
// is shown as MODELLED / SYNTHETIC (never passed off as real). Display only: no rule reads it.

export const PROVENANCE = Object.freeze({
  REAL_LIVE: 'REAL LIVE MARKET DATA',
  REAL_HISTORICAL: 'REAL HISTORICAL MARKET DATA',
  MODELLED: 'MODELLED / SYNTHETIC',
  REPLAY: 'HISTORICAL REPLAY',
  TEST: 'TEST FIXTURE / DEMO',
  PAPER_OUTCOME: 'LIVE-DATA PAPER OUTCOME',
});
export const PROVENANCE_LABELS = Object.freeze(Object.values(PROVENANCE));
export const PROVENANCE_CONTEXTS = Object.freeze(['market', 'backtest', 'paper']);

// raw label (upper case) -> member, the same in every context (JSON literal: the server test reads it)
const ANY = {
  "MODELLED": "MODELLED", "MODELLED|5MINUTE": "MODELLED", "MODELLED|MINUTE": "MODELLED",
  "MODELLED_BACKTEST": "MODELLED", "SYNTHETIC": "MODELLED", "BACKTEST": "MODELLED",
  "REPLAY": "REPLAY", "REPLAY / SIMULATED": "REPLAY", "REPLAYED_INTO_LIVE": "REPLAY",
  "TEST / HISTORICAL REPLAY": "REPLAY", "TEST / HISTORICAL REPLAY (SIMULATED)": "REPLAY",
  "TEST DATA": "REPLAY", "TEST DATA (SIMULATED)": "REPLAY", "RESEARCH / SIMULATED": "MODELLED",
  "TEST": "TEST", "DEMO": "TEST", "MOCK": "TEST", "SIMULATED": "TEST", "FIXTURE": "TEST",
  "PAPER": "PAPER_OUTCOME", "PAPER / SIMULATED": "PAPER_OUTCOME", "PAPER_LIVE": "PAPER_OUTCOME",
  "PAPER / SIMULATED (LIVE IDEAS)": "PAPER_OUTCOME",
  "PAPER / SIMULATED OUTCOMES · YOUR OWN REVIEW": "PAPER_OUTCOME", "PAPER · NOT YOUR TRADE": "PAPER_OUTCOME"
};
// raw labels whose meaning depends on where they are stored (JSON literal: the server test reads it)
const BY_CONTEXT = {
  "market": {"LIVE": "REAL_LIVE", "REAL_OPTION": "REAL_LIVE", "EQUITY": "REAL_LIVE"},
  "backtest": {"REAL_OPTION": "REAL_HISTORICAL", "REAL_OPTION|MINUTE": "REAL_HISTORICAL",
    "EQUITY": "REAL_HISTORICAL", "LIVE": "REAL_HISTORICAL"},
  "paper": {"LIVE": "PAPER_OUTCOME", "REAL_OPTION": "PAPER_OUTCOME", "EQUITY": "PAPER_OUTCOME"}
};

/** The member key of a stored label in a context, or null when the label is not in the table. */
export function provenanceKey(raw, context) {
  const word = String(raw ?? '').trim().toUpperCase();
  const own = Object.keys(PROVENANCE).find(k => PROVENANCE[k] === word);
  if (own) return own;
  return (BY_CONTEXT[context] || {})[word] || ANY[word] || null;
}

/** The plain label shown for a stored label; an unknown one is shown as MODELLED / SYNTHETIC (never as real). */
export function provenanceLabel(raw, context) {
  return PROVENANCE[provenanceKey(raw, context) || 'MODELLED'];
}

/** {context: {raw: plain label}}: the table the server's copy is checked against. */
export function provenanceTable() {
  return Object.fromEntries(PROVENANCE_CONTEXTS.map(ctx => [ctx, Object.fromEntries(
    Object.entries({...ANY, ...BY_CONTEXT[ctx]}).map(([raw, key]) => [raw, PROVENANCE[key]]))]));
}

// UI refinement X16 (review of 16 Nov 2026: seven label styles, "MODELLED / SYNTHETIC", "LIVE-DATA PAPER OUTCOME",
// "RESEARCH", all caps in card bodies): the ONE short chip word of a provenance, drawn in the card head
// (components/ui/ProvenanceChip). The long label stays its tooltip. Real past prices say so ("Past prices"); a demo or test
// fixture always says "Demo"; AI output is the AI chip (components/ui/AiLabel), never a provenance.
export const PROVENANCE_CHIP = Object.freeze({
  REAL_LIVE: 'Live', REAL_HISTORICAL: 'Past prices', MODELLED: 'Modelled', REPLAY: 'Replay', TEST: 'Demo', PAPER_OUTCOME: 'Paper',
});
// A research pick (Home's watchlist, a research rule's line: the server labels it RESEARCH) is research, not a modelled
// result: its chip says so. Chip words only; the six stored labels (PROVENANCE) are unchanged.
const RESEARCH_CHIP = Object.freeze({key: 'RESEARCH', word: 'Research', title: 'Research: not tested yet'});

/** {word, title, key} for a stored label or a PROVENANCE label in a context; an unknown one is "Modelled". */
export function provenanceChip(raw, context) {
  if (String(raw ?? '').trim().toUpperCase() === 'RESEARCH') return RESEARCH_CHIP;
  const key = provenanceKey(raw, context) || 'MODELLED';
  return {key, word: PROVENANCE_CHIP[key], title: PROVENANCE[key]};
}

/** Only a LIVE-DATA PAPER OUTCOME is paper proof (as the server's counts_as_paper_proof). */
export const countsAsPaperProof = label => label === PROVENANCE.PAPER_OUTCOME;
