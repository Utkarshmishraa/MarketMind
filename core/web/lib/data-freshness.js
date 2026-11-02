// T-2509 W (design 8.1: "Data freshness covers prices and capture in one header chip"): the web READER of the one
// data-freshness answer. The server computes it once (core/ideas/header_facts.py data_freshness, served on
// GET /api/ideas/operations/board as header.data: {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN,
// capture_reason, as_of, market_open}); this file only words it: "Prices 2 s · capture OK". The tone follows the served
// capture verdict (the server folds a tick older than its limit in session into GAP). A board without header.data (an
// older decisions service during a rolling deploy) is "Data: not checked" with that reason, never an answer of our own.
// The status read age is the tooltip, never the chip. Details: System › Services and jobs (Data collection). Pure.
import {durationText} from './ui-core/age.js';

const obj = v => (v && typeof v === 'object' && !Array.isArray(v) ? v : null);
const NOT_SERVED = 'the decisions service did not send its data answer (an older version may be answering during a deploy)';
/** capture -> [word, tone in session, tone off-market] */
const CAPTURE = Object.freeze({OK: ['capture OK', 'ok', 'ok'], GAP: ['capture gap', 'act', 'act'], RESTING: ['capture resting', 'info', 'info'],
  DOWN: ['capture down', 'crit', 'act']});

/**
 * The Data chip: {text, tone, title}. `lean` = the shell's lean board view (lib/shell-health.js; its header.data),
 * `pending` / `failed` = the read state, `at` = when the strip last read the status, `now` = the clock.
 */
export function dataFreshness({lean, pending = false, failed = false, at = null, now}) {
  const statusAge = Number.isFinite(at) && Number.isFinite(now) ? Math.max(0, Math.round((now - at) / 1000)) : null;
  const readLine = statusAge === null ? 'status not read yet' : `status read ${durationText(statusAge)} ago`;
  if (!obj(lean?.header)) {
    if (pending && !failed) return {text: 'Data …', tone: 'info', title: `Reading the data status · ${readLine}`};
    return {text: 'Data: not known', tone: 'act', title: `The system status could not be read · ${readLine}`};
  }
  const d = obj(lean.header.data);
  const capture = d && CAPTURE[d.capture];
  if (!capture) return {text: 'Data: not checked', tone: 'act', title: `Not checked: ${NOT_SERVED} · ${readLine}`};
  const open = d.market_open === true;
  const age = typeof d.prices_age_seconds === 'number' && Number.isFinite(d.prices_age_seconds) ? d.prices_age_seconds : null;
  const prices = !open ? 'Prices closed' : age === null ? 'Prices not known' : `Prices ${durationText(age)}`;
  const priceLine = !open ? 'Market closed: the last session’s prices'
    : age === null ? 'The newest tick age is not reported'
      : `Newest tick ${durationText(age)} old${Number.isFinite(d.budget_seconds) ? ` (old after ${d.budget_seconds} s)` : ''}`;
  const tone = failed ? (capture[open ? 1 : 2] === 'ok' ? 'act' : capture[open ? 1 : 2]) : capture[open ? 1 : 2];
  return {text: `${prices} · ${capture[0]}`, tone,
    title: [failed ? 'Last known status (the latest check failed)' : '', priceLine, d.capture_reason || '', readLine].filter(Boolean).join(' · ')};
}
