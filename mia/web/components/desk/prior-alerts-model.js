// T-2230 (live 29 Oct, Desk 'Previous session'): the Earlier alerts lines in words. Before, a line read
// "PLAN_EXIT_REACHED · RELIANCE26NOV1200CE (personal)" twice (the alert's name and its summary are the same text), and a
// withdrawn idea that had been entered read "Result: Open". Pure: the event in words (the one plain-words map), the
// contract's display name (lib/personal-trades kiteDisplayName), the summary only when it says something more, and the
// result from the idea's own status when it ended without an exit.
import {plainLabel, plainText} from '@/lib/ui-core/plain-words.js';
import {fmtPrice, kiteDisplayName} from '@/lib/personal-trades';
import rFormat from '@/lib/r-format.js';   // T-2155: the one R text

const isNum = v => typeof v === 'number' && Number.isFinite(v);
export const ideaIdOf = alert => alert?.idea_id || alert?.payload?.idea_id || alert?.detail?.idea_id || null;

/** The contract or stock an alert is about, as the Desk names it ("RELIANCE NOV 1200 CE"). */
export function alertContract(alert = {}) {
  if (alert.tradingsymbol) {
    const name = kiteDisplayName({tradingsymbol: alert.tradingsymbol, underlying: alert.symbol || undefined});
    if (name) return name;
  }
  // a stored name is "<EVENT WORDS> · <contract>[ (personal)]": the contract is the part after the event
  const raw = String(alert.name || '').replace(/\s*\(personal\)\s*$/i, '');
  const tail = raw.includes(' · ') ? raw.slice(raw.indexOf(' · ') + 3) : '';
  return tail || alert.symbol || '—';
}

/** {when, tier, event, contract, own, summary}: one alert line; summary is '' when it only repeats the name. */
export function alertLine(alert = {}) {
  const own = String(alert.category || '').toUpperCase() === 'PERSONAL_TRADE' || /\(personal\)\s*$/i.test(String(alert.name || ''));
  const contract = alertContract(alert);
  const summary = String(alert.summary || '').trim();
  const repeats = !summary || summary === String(alert.name || '').trim() || summary.includes(String(alert.event_type || '\u0000'));
  return {tier: plainLabel(alert.tier || 'alert'), event: plainLabel(alert.event_type || 'Alert'), contract, own,
    summary: repeats ? '' : plainText(summary)};
}

// an idea that ended without an exit: its status says what happened (WITHDRAWN, CANCELLED, EXPIRED)
const ENDED = {WITHDRAWN: 'Withdrawn', CANCELLED: 'Cancelled', EXPIRED: 'Expired', INVALIDATED: 'Cancelled', LAPSED: 'Lapsed'};

/** The idea's result in words, from the session outcomes read. */
export function resultText(alert, outcomes, outcomeError) {
  if (outcomes == null) return outcomeError ? 'Result unavailable' : 'Checking result…';
  const id = ideaIdOf(alert);
  if (!id) return 'No linked result';
  const outcome = (outcomes || []).find(row => String(row?.idea_id || '') === String(id));
  if (!outcome) return 'No result recorded';
  const status = String(outcome.status || '').toUpperCase(), result = String(outcome.outcome || '').toUpperCase();
  const ended = ENDED[status];
  let head;
  if (ended && (result === 'NOT_ENTERED' || !result)) head = `${ended} before entry`;
  else if (ended && result === 'OPEN') {
    head = `${ended} after entry${isNum(outcome.entry) ? ` at ₹${fmtPrice(outcome.entry)}` : ''} · no exit recorded`;
  } else if (result === 'OPEN') head = 'Still open';
  else head = plainLabel(outcome.outcome || outcome.status || 'Result recorded');
  const parts = [head];
  if (isNum(outcome.r_multiple)) parts.push(rFormat.rText(outcome.r_multiple));
  if (isNum(outcome.net_rupees_1_lot)) parts.push(`${outcome.net_rupees_1_lot < 0 ? '−' : ''}₹${Math.abs(outcome.net_rupees_1_lot).toLocaleString('en-IN')} net per lot`);
  if (outcome.reason) parts.push(plainText(String(outcome.reason)));
  return parts.join(' · ');
}
