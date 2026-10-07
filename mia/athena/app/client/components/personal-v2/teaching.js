// T-391 teaching layer, written for THIS page (T-389 section 13 patterns): a "why" on every chip, a glossary shown as an
// overlay, one Learn line per step and a five-step tour. Learn mode is OFF by default (and stays OFF during the session
// unless the user turns it on; remembered per browser, a convenience only). The tour never starts by itself.
// Sources: trade_tracker/analytics.py, config/costs.yaml, risk.yaml, risk_budget.yaml, early_exit.yaml, broker_rules.yaml,
// D-001, D-006, T-353, T-400.

export const WHY = {
  noStop: 'No stop is recorded for this position (neither the MIA rule stop nor yours), so the money at risk and trade R cannot be measured and no stop alert can fire. "Set my stop" records it for R and the outcome only; no order is placed.',
  noStopClosed: 'No stop was recorded while this trade was open, so trade R is unknown. It is never imputed afterwards.',
  stopReached: 'The price is at or through the stop the risk is measured to. The line shows how far past the stop, what that costs, the time since and the quantity still to exit. Options have no SL-M: the exit is a limit order you place in Kite.',
  timeExit: 'The plan exit time (early_exit.yaml time_stop.last_exit_ist) has passed with the position still open. An intraday option still open after it is a classic avoidable loss. MIS positions are squared off by Zerodha at its MIS time.',
  planExit: 'The plan exit time is within the reminder window (early_exit.yaml time_stop.minutes_before).',
  expires: 'This contract expires today. Time value is zero at expiry; a stock option held in the money is physically settled.',
  earlyExit: 'An early-exit warning from the Tracker fired on this position (see the events).',
  stopSet: 'A stop is recorded and nothing needs attention now. This is the Tracker\'s state, not advice to hold.',
  ruleBroken: 'At least one rule the product can measure from your fills and config was broken. The review names each rule and its cost.',
  keptRules: 'Every rule the product could measure held. Rules it cannot measure yet are listed as UNAVAILABLE.',
  reviewReady: 'This trade closed today and its review is ready. It never opens by itself.',
};

export const LEARN = {
  alert: 'A trade that started from an MIA alert links back to it here, with the delay and the premium move against the chase limit.',
  idea: 'For a trade of your own, the MIA rule levels are still computed: they show where the rules would put the stop and targets.',
  evidence: 'Evidence exists only for an Orchestrator idea: the checks as at approval and the backtest.',
  risk: 'trade R is measured from the stop recorded at entry. Moving the stop later never changes it; the move is shown as a fact.',
  approval: 'Only an Orchestrator idea has an approval. Your own trades show N/A here.',
  trade: 'Every figure comes from your Kite fills (FIFO). Gross while open; net after charges once closed.',
  outcome: 'The review uses only your own rules and fills: what held, what broke and what it cost. Not advice.',
};

export const GLOSSARY = [
  ['trade R', 'A result divided by this trade\'s own risk: |entry − stop recorded at entry| × quantity.', 'Used to review a trade. A later stop move never changes it.', 'Tracker r_basis; T-400'],
  ['R (acct)', 'Rupees divided by 1R, your risk per trade today.', 'Used to size and to compare a trade with your account. Earlier days need the 1R of that day.', 'risk_budget.yaml; T-400'],
  ['1R and the capital cap', '1R = your risk percent × Kite start-of-day cash, frozen for the day. The capital cap limits the premium per trade.', 'Lots that fit = the smaller of lots by risk (all-in loss) and by the cap.', 'risk_budget.yaml; T-400'],
  ['Fills basis', 'Entry, exit and P&L come from your executed fills, first in first out. Kite\'s day-average price is never used.', 'Gross until the close; net = gross − charges.', 'T-253; fills_basis.py'],
  ['Charges', 'Brokerage ₹20 per executed order + GST, STT 0.15% on the sell, exchange, SEBI and stamp duty.', 'Charged per order, so a partial exit pays brokerage again.', 'costs.yaml (zerodha.com/charges)'],
  ['Stop and trail', 'The MIA rule stop (and its trail) and your own stop. Risk now uses the farther of the two from price; trade R uses the stop recorded at entry.', 'The MIA rule stop is preferred for trade R when both existed at entry.', 'Tracker stop_for_risk; T-400'],
  ['Partial exit', 'Part of the position sold while the rest stays open. A leg runs flat to flat, so the realised part sits inside an open leg.', 'Realised today includes it; each exit order pays brokerage.', 'fills_basis.py'],
  ['Plan exit and MIS square-off', 'Plan exit 15:15 is your policy time. Zerodha squares off MIS F&O at its MIS time; NRML is not squared off. F&O trades to 15:40.', 'From early_exit.yaml, broker_rules.yaml and the session schedule.', 'D-001; broker_rules.yaml (Zerodha support)'],
  ['Exit slip', 'How far past the stop the exit filled: points, rupees, trade R and R (acct).', 'A 1-2 point slip on a 16-point NIFTY ATM stop is 0.06-0.13 trade R.', 'Tracker exit_slip'],
  ['n and interval', 'How many trades a figure rests on, and its 95% range.', 'A rate needs n ≥ 20 before it is a headline.', 'analytics.py'],
  ['What to fix', 'Measured behaviour checks (revenge, averaging down, late day...) with their rule, n and rupee impact.', 'A check below its minimum sample says "not enough data".', 'analytics.py; T-353'],
  ['Daily budget', 'Daily limit × 1R. Used = realised net loss + the loss if every open stop fills.', 'ADVISORY: shown, never blocks (D-006).', 'daily_budget.py; T-400'],
];

export const TOUR = [
  ['Strip', 'Today in one line: realised (incl. partial exits), open P&L with the Kite age, the loss if every stop fills (UNAVAILABLE while a position has no stop) and the trade count.'],
  ['List', 'Open now, closed today and earlier trades. Filters keep their lane headers. The chip says why a row needs you.'],
  ['Trade file', 'One trade, one file: the same seven steps as the Orchestrator desk where they apply. N/A steps keep their place.'],
  ['Review', 'Step 7 of a closed trade: what happened and what to learn, from your own rules and fills.'],
  ['Performance', 'Tables by default (equity by day, trade-R buckets, rule adherence, calendar); charts open on request.'],
];

export const LEARN_KEY = 'mia.pt.learn';
export function readLearn(storage) {
  try { return (storage ?? globalThis.localStorage)?.getItem(LEARN_KEY) === 'on'; } catch { return false; }
}
export function writeLearn(on, storage) {
  try { (storage ?? globalThis.localStorage)?.setItem(LEARN_KEY, on ? 'on' : 'off'); } catch { /* preference only */ }
}
