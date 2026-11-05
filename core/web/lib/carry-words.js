"use strict";

// T-2100 (owner 28 Oct 2026): a carried option (NRML / CNC, expiry after today) has no plan exit; the Desk's MY
// TRADES row and the Trades position card show what holding it means instead. The numbers are the Tracker's
// (time_facts.carry, built once in core/orchestrator/option_guide.py time_facts); this file only puts them into words.
const {sentenceMoney} = require('./ui-core/money.js');   // R11-13: the one rupee format
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
const num = v => typeof v === 'number' && Number.isFinite(v);

function dayMonth(iso) {
  const m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(iso || ''));
  return m ? `${Number(m[3])} ${MONTHS[Number(m[2]) - 1]}` : null;
}

/** null when the plan exit applies (an intraday plan) or the Tracker sent no carry block. */
function carryWords(timeFacts) {
  const t = timeFacts && typeof timeFacts === 'object' ? timeFacts : null;
  const c = t && t.plan_exit_applies === false && t.carry && typeof t.carry === 'object' ? t.carry : null;
  if (!c) return null;
  const kind = c.expiry_kind === 'MONTHLY' ? 'Monthly expiry' : c.expiry_kind === 'WEEKLY' ? 'Weekly expiry' : 'Expiry';
  const day = dayMonth(c.expiry);
  // T-2849: the Tracker's one count (shared.session.trading_sessions_to_expiry: today not counted, the expiry day
  // counted), in the words System uses for the same expiry
  const sessions = num(c.sessions_left) ? ` · ${c.sessions_left} session${c.sessions_left === 1 ? '' : 's'} left after today` : '';
  const cost = num(c.holding_cost_rupees_per_lot_day)
    ? `Holding cost ≈ ${sentenceMoney(c.holding_cost_rupees_per_lot_day)} per lot per day (time decay, approximate)`
    : 'Holding cost per day: not available (no implied volatility or spot for this leg)';
  return {
    expiry: `${kind}${day ? ` ${day}` : ''}${sessions}`,
    cost, costTitle: c.holding_cost_label || '',
    gap: c.gap_note || 'Overnight gap risk: the stop does not protect against a gap',
    // T-2500: the plan exit time is the Tracker's (time_stop.last_exit_ist, one config value), never a literal here
    noPlanExit: `Carried position: no ${/^\d{2}:\d{2}$/.test(String(c.plan_exit_hhmm || '')) ? `${c.plan_exit_hhmm} ` : 'plan '}exit (the plan exit time is for intraday plans)`,
  };
}

module.exports = {carryWords, dayMonth};
