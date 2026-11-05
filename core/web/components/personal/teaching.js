import {createLearnPreference} from '../ui/learn-preference';

// T-391 teaching layer, written for THIS page (T-389 section 13 patterns): a "why" on every chip (the glossary is
// lib/glossary.js, T-2551), one Learn line per step and a five-step tour. Learn mode is OFF by default (and stays OFF during the session
// unless the user turns it on; remembered per browser, a convenience only). The tour never starts by itself.
// Sources: trade_tracker/analytics.py, config/costs.yaml, risk.yaml, early_exit.yaml, broker_rules.yaml,
// D-001, D-006, T-353, T-400, T-885 (facts only: no personal account unit or budget).

export const WHY = {
  noStop: 'No stop is recorded for this position (neither the rule stop nor yours), so the money at risk and trade R cannot be measured and no stop alert can fire. "Set my stop" records it for R and the outcome only; no order is placed.',
  noStopClosed: 'No stop was recorded while this trade was open, so trade R is unknown. It is never imputed afterwards.',
  stopReached: 'The price is at or through the stop the risk is measured to. The line shows how far past the stop, what that costs, the time since and the quantity still to exit. Options have no SL-M: the exit is a limit order you place in Kite.',
  timeExit: 'The plan exit time (early_exit.yaml time_stop.last_exit_ist) has passed with the position still open. An intraday option still open after it is a classic avoidable loss. MIS positions are squared off by Zerodha at its MIS time.',
  planExit: 'The plan exit time is within the reminder window (early_exit.yaml time_stop.minutes_before).',
  expires: 'This contract expires today. Time value is zero at expiry; a stock option held in the money is physically settled.',
  earlyExit: 'An early-exit warning from your trade record fired on this position (see the events).',
  planExitReached: 'The plan exit time passed with the position still open (your trade record\'s latest advice on this leg, with its time). Advice from the rule levels: your stop in force is what is watched.',
  planRestarted: 'Held past the rule stop: the rule stop was hit and you still hold the trade, so the rule plan started again from the price (a new stop that only tightens and new targets). Advice only: your own plan or GTT stop still wins.',
  trailHit: 'Rule exit hit: the price traded at or through the rule trailing stop (the latest advice on this leg, with its time), so the rule said exit. Advice only: your stop in force is what is watched.',
  targetHit: 'The price reached a rule target (the latest advice on this leg, with its time and the level it was recorded against). Advice only, not an order.',
  stopSet: 'A stop is recorded and nothing needs attention now. This is your trade record\'s state, not advice to hold.',
  ruleBroken: 'At least one rule the product can measure from your fills and config was broken. The review names each rule and its cost.',
  keptRules: 'Every rule the product could measure held. Rules it cannot measure yet are listed as not checked.',
  notReviewed: 'Your trade record sent no rule review for this trade (an older record), so no rule is judged here.',
  reviewReady: 'This trade closed today and its review is ready. It never opens by itself.',
};

export const LEARN = {
  alert: 'A trade that started from an alert links back to it here, with the delay and the premium move against the chase limit.',
  idea: 'For a trade of your own, the rule levels are still computed: they show where the rules would put the stop and targets.',
  evidence: 'Evidence exists only for an ideas service idea: the checks as at approval and the backtest.',
  risk: 'trade R is measured from the stop recorded at entry. Moving the stop later never changes it; the move is shown as a fact.',
  approval: 'Only an ideas service idea has an approval. Your own trades show N/A here.',
  trade: 'Every figure comes from your Kite fills (FIFO). Gross while open; net after charges once closed.',
  outcome: 'The review uses only your own rules and fills: what held, what broke and what it cost. Not advice.',
};

export const LEARN_KEY = 'mia.pt.learn';
export const {readLearn, writeLearn} = createLearnPreference(LEARN_KEY);
