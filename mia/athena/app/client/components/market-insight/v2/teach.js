// T-392 teaching layer for Market insight v2: glossary, the 5-step tour, Learn lines and "why these readings?" text.
// Definitions come from the service's own code and the decisions they cite (options.py, labels.js,
// market_context.yaml, D-002, D-005, T-320, T-372). No threshold is taught as a signal (review must-fix 9): PCR is
// taught with its two readings, build-up as "consistent with", OI concentration with its caveat.

export const GLOSSARY = {
  kite: { label: 'Kite-derived', plain: 'Every Insight number comes from Kite data, reshaped by the Insight data service.',
    product: 'Never counted as independent confirmation of Kite in a gate or in idea evidence.', source: 'ARCHITECTURE.md; labels.js PROVIDER_NOTE' },
  oi: { label: 'Open interest (OI)', plain: 'Contracts still open at a strike. Kite reports OI in units (quantity); NSE calls one lot a contract, so lots = units ÷ lot size.',
    product: 'Shown in lakh units and in lots side by side. OI shows where contracts are open, not who holds them.', source: 'labels.js; Kite instrument list (lot size)' },
  pcr: { label: 'PCR and its window', plain: 'Put OI divided by call OI over a named set of strikes. A high PCR can mean put writing or put hedging; OI cannot tell which.',
    product: 'Every PCR names its window: the ATM ±2 corridor, one strike, or the recorded ATM ±20 window (never all listed strikes). No PCR level is a signal.', source: 'options.py ALL_RECORDED; T-372' },
  buildup: { label: 'OI build-up', plain: 'Price change paired with OI change at a strike since the first recorded snapshot of the same day (T-898; not vs the previous session): long build-up, short build-up, short covering, long unwinding.',
    product: 'As the service classes it, with counts per side; Unclassified below materiality. One trade can open or close a position for either side: "consistent with", never proof.', source: 'options.py buildup; labels.js' },
  wall: { label: 'OI concentration (wall)', plain: 'The strike with the largest put or call OI in the recorded window.',
    product: 'No evidence it acts as support or resistance; the holder side is unobservable. Shown with its runner-up, and WEAK when its margin over the runner-up is small.', source: 'options.py WALLS_CAVEAT' },
  maxpain: { label: 'Max pain', plain: 'The strike at which the summed intrinsic value of all open options at expiry is smallest.',
    product: 'Descriptive only: no evidence it attracts the index.', source: 'options.py MAX_PAIN_DEFINITION' },
  flow: { label: 'Flow agreement index', plain: 'How one-sided the OI-change premium flow is, 0-100.',
    product: 'Uncalibrated; not a probability. A different number from the rule agreement index.', source: 'signals_api.py agreement_index; labels.js AGREEMENT_NOTE' },
  rule: { label: 'Rule agreement index', plain: 'How one-sided the rule readings are, 0-100.',
    product: 'Uncalibrated; not a probability. Rule matches are unvalidated: a condition, not a forecast.', source: 'signals_api.py; T-372' },
  atm: { label: 'ATM ±2', plain: 'The at-the-money strike and two strikes on each side: five strikes.',
    product: 'The corridor most panels use (market_context.yaml buildup.atm_strikes_each_side).', source: 'market_context.yaml' },
  iv: { label: 'Model IV, delta, theta', plain: 'Model IV (spot, no dividend): the volatility that makes Black-Scholes on spot match the premium; NSE\'s chain IV uses a different rate and will differ. Delta: premium change per index point. Theta: premium lost per day.',
    product: 'Model values at the recorded IV; unstable on expiry day (under 1 day to the settlement instant, session_schedule.yaml index_option_expiry_instant). IV percentile reads n/a until 20 sessions are recorded.', source: 'options.py years_to_expiry; T-320' },
  spread: { label: 'Bid-ask spread', plain: 'Ask minus bid: what a round trip costs before any move.',
    product: 'From Kite market depth in the chain snapshot, in ₹, ₹ per lot and % of the bid/ask mid, against the option-quality limit in risk.yaml (UNVALIDATED).', source: 'options.py best(); risk.yaml option_quality' },
  vol: { label: 'Volatility context', plain: "India VIX: the market's 30-day implied volatility for NIFTY.",
    product: 'Context only: no decision value (D-005).', source: 'D-005' },
  frozen: { label: 'Spot frozen', plain: 'From 15:15 the published index stops moving until the closing auction ends; options keep trading.',
    product: 'Spot-based values (spot vs strike, IV, delta, distances) read UNAVAILABLE in that window.', source: 'session_schedule.yaml INDEX frozen; NSE/CMTR/73362' },
};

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
    learn: 'OI shows where contracts are open, not who holds them or where price must turn. Read the margin to the runner-up before trusting a "wall".', terms: ['wall', 'maxpain', 'oi', 'pcr'] },
  q2: { why: 'Each class pairs the price change and the OI change at one strike since the first recorded snapshot of the same day (not vs the previous session), as the Insight service classes it.',
    learn: 'Short build-up = price down with OI up: consistent with new writing, not proof of who traded. One trade can open or close a position for either side, so read the counts on both sides.', terms: ['buildup', 'flow', 'atm'] },
  q3: { why: 'Bid/ask come from Kite market depth in the chain snapshot; the spread is checked against the option-quality limit the desk gate uses (risk.yaml, UNVALIDATED).',
    learn: 'What one lot costs to enter and exit: the spread per lot first, then the premium and the lots traded.', terms: ['spread', 'iv', 'oi'] },
  q4: { why: 'The original Insight rules, computed by the Insight data service; scores and every cut-off are UNCALIBRATED and carry no measured edge.',
    learn: 'A rule match is a condition, not a forecast. Read the reason column, not the score.', terms: ['rule', 'atm'] },
  q5: { why: 'Kite index values from the Insight data service; the index has no volume, so its VWAP is unavailable (D-002).',
    learn: 'Numbers answer the question; the chart is reference, on request.', terms: ['vol', 'wall', 'frozen'] },
  ref: { why: 'Material kept for comparison, not used in session.', learn: 'MarketMind ideas are long options only.', terms: ['kite'] },
};

/** Band card "why?" text, keyed by card id. */
export const BAND_WHY = {
  spot: 'Spot from Kite via the Insight data service; ATM is the strike nearest spot. From 15:15 spot is frozen by the closing auction and spot-based values read UNAVAILABLE.',
  expiry: 'The contract date Kite lists (never inferred from a weekday). A holiday on the expiry day moves it to the previous trading day (NSE/FAOP/68747). No automatic switch to the next series.',
  pcr: 'Two windows, two numbers; neither is a signal. A high PCR can mean put writing or put hedging.',
  walls: 'The largest put and call OI strikes with their runner-up and margin. Not support or resistance (options.py WALLS_CAVEAT).',
  buildup: 'Counts per side over the ATM ±2 corridor since the first recorded snapshot of the same day (not vs the previous session), as the service classes them.',
  maxpain: 'The strike where the summed intrinsic value of all open options at expiry is smallest, over the recorded ATM ±20 window. Descriptive only: no evidence it attracts the index.',
  data: 'The flow agreement index measures how one-sided the OI-change premium flow is; the rule agreement index (in "What do the rules read?") is a different number.',
};
