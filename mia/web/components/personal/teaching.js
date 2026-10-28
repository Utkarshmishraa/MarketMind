import {createLearnPreference} from '../ui/learn-preference';

// T-391 teaching layer, written for THIS page (T-389 section 13 patterns): a "why" on every chip, a glossary shown as an
// overlay, one Learn line per step and a five-step tour. Learn mode is OFF by default (and stays OFF during the session
// unless the user turns it on; remembered per browser, a convenience only). The tour never starts by itself.
// Sources: trade_tracker/analytics.py, config/costs.yaml, risk.yaml, early_exit.yaml, broker_rules.yaml,
// D-001, D-006, T-353, T-400, T-885 (facts only: no personal account unit or budget).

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
  keptRules: 'Every rule the product could measure held. Rules it cannot measure yet are listed as not checked.',
  notReviewed: 'The Tracker sent no rule review for this trade (an older Tracker), so no rule is judged here.',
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
  ['trade R', 'A result divided by this trade\'s own risk: |entry − stop recorded at entry| × quantity.', 'Used to review a trade. A later stop move never changes it.', 'Tracker R basis'],
  ['Kite cash and lots', 'Kite cash is your account cash as Kite last reported it, with its age.', 'Lots the cash allows = Kite cash ÷ the cash one lot needs. A fact, not a size instruction.', 'Kite margins (read-only)'],
  ['Fills basis', 'Entry, exit and P&L come from your executed fills, first in first out. Kite\'s day-average price is never used.', 'Gross until the close; net = gross − charges.', 'fill matching (fills_basis.py)'],
  ['Charges', 'Brokerage ₹20 per executed order + GST, STT 0.15% on the sell, exchange, SEBI and stamp duty.', 'Charged per order, so a partial exit pays brokerage again.', 'costs.yaml (zerodha.com/charges)'],
  ['Stop and trail', 'The MIA rule stop (and its trail) and your own stop. Risk now uses the farther of the two from price; trade R uses the stop recorded at entry.', 'The MIA rule stop is preferred for trade R when both existed at entry.', 'Tracker stop used for risk'],
  ['Partial exit', 'Part of the position sold while the rest stays open. A leg runs flat to flat, so the realised part sits inside an open leg.', 'Realised today includes it; each exit order pays brokerage.', 'fills_basis.py'],
  ['Plan exit and MIS square-off', 'Plan exit 15:15 is your policy time for intraday plans (MIS, a contract expiring today, an intraday idea); a carried NRML option has no plan exit and shows its expiry, holding cost per day and gap risk instead. Zerodha squares off MIS F&O at its MIS time; NRML is not squared off. F&O trades to 15:40.', 'From early_exit.yaml, broker_rules.yaml and the session schedule.', 'broker_rules.yaml (Zerodha support)'],
  ['Exit slip', 'How far past the stop the exit filled: points, rupees and trade R.', 'A 1-2 point slip on a 16-point NIFTY ATM stop is 0.06-0.13 trade R.', 'Tracker exit_slip'],
  ['n and interval', 'How many trades a figure rests on, and its 95% range.', 'A rate needs n ≥ 20 before it is a headline.', 'analytics.py'],
  ['What to fix', 'Measured behaviour checks (revenge, averaging down, late day...) with their rule, n and rupee impact.', 'A check below its minimum sample says "not enough data".', 'trade analytics'],
  ['Loss if every stop fills', 'The open risk: from entry to each current stop, charges and slippage included.', 'A fact; nothing is blocked.', 'Orchestrator day risk: open risk'],
];

export const TOUR = [
  ['Strip', 'Today in one line: realised (incl. partial exits), open P&L with the Kite age, the loss if every stop fills (not available while a position has no stop) and the trade count.'],
  ['List', 'Open now, closed today and earlier trades. Filters keep their lane headers. The chip says why a row needs you.'],
  ['Trade file', 'One trade, one file: the same seven steps as the Orchestrator desk where they apply. N/A steps keep their place.'],
  ['Review', 'Step 7 of a closed trade: what happened and what to learn, from your own rules and fills.'],
  ['Performance', 'Tables by default (equity by day, trade-R buckets, rule adherence, calendar); charts open on request.'],
];

export const LEARN_KEY = 'mia.pt.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
