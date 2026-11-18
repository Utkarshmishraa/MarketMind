// T-2509 W (design 8.1: "Data freshness covers prices and capture in one header chip"): the web READER of the one
// data-freshness answer. The server computes it once (core/ideas/header_facts.py data_freshness, served on
// GET /api/ideas/operations/board as header.data: {prices_age_seconds, budget_seconds, capture OK|GAP|RESTING|DOWN,
// capture_reason, as_of, market_open}); this file only words it: "Prices 2 s · capture OK". The tone follows the served
// capture verdict (the server folds a tick older than its limit in session into GAP). A board without header.data (an
// older decisions service during a rolling deploy) is "Data: not checked" with that reason, never an answer of our own.
// The status read age is the tooltip, never the chip. Details: System › Health (Data collection). Pure.
import {ageOf, coarseDuration, durationText} from './ui-core/age.js';
import {offMarketMode} from './ui-core/session-mode.js';
import {dayWords, istDateKey} from './ist-format.js';

// A served JSON body: its fields are read as the server sends them.
// eslint-disable-next-line @typescript-eslint/no-explicit-any
type Served = Record<string, any>;
const obj = (v: unknown): Served | null => (v && typeof v === 'object' && !Array.isArray(v) ? (v as Served) : null);
const NOT_SERVED = 'the decisions service did not send its data answer (an older version may be answering during a deploy)';
/** capture -> [word, tone in session, tone off-market] */
const CAPTURE: Readonly<Record<string, readonly [string, string, string]>> = Object.freeze({OK: ['capture OK', 'ok', 'ok'], GAP: ['capture gap', 'act', 'act'], RESTING: ['capture resting', 'info', 'info'],
  DOWN: ['capture down', 'crit', 'act']});

/**
 * The Data chip: {text, tone, title}. `lean` = the shell's lean board view (lib/shell-health.ts; its header.data),
 * `pending` / `failed` = the read state, `at` = when the strip last read the status, `now` = the clock.
 */
export type Chip = {text: string; tone: string; title: string};
export function dataFreshness({lean, pending = false, failed = false, at = null, now}: {lean: Served | null | undefined; pending?: boolean;
  failed?: boolean; at?: number | null; now?: number}): Chip {
  const statusAge = Number.isFinite(at) && Number.isFinite(now) ? Math.max(0, Math.round(((now as number) - (at as number)) / 1000)) : null;
  const readLine = statusAge === null ? 'status not read yet' : `status read ${durationText(statusAge)} ago`;
  if (!obj(lean?.header)) {
    if (pending && !failed) return {text: 'Data …', tone: 'info', title: `Reading the data status · ${readLine}`};
    return {text: 'Data: not known', tone: 'act', title: `The system status could not be read · ${readLine}`};
  }
  const d = obj(lean?.header.data);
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

// UI refinement X5 (review of 16 Nov 2026, market closed: Home "STALE · 1 min", Paper "STALE · 3 d", Charts "Loading
// levels", Option chain "OI change: LOADING", Strategies "No price"): the ONE off-market rule for a value on any page.
// When the market is closed (the shell's one session answer, lib/ui-core/session-mode.js; never a clock of its own)
// a value shows the last good value with "Closed · as of close", never STALE and never an endless loader. A value older
// than the last session is measured against that session ("From Fri 13 Nov"), never against the clock. In session (or
// while the session is not known) the usual age rule applies (lib/ui-core/age.js).
export const CLOSED_CHIP = 'Closed · as of close';
export const NOT_RECORDED = 'Not recorded';

/** true when the shell's session answer says the market is closed (CLOSED / HOLIDAY). `session` = useShellSession(). */
export const marketClosed = (session: unknown): boolean => offMarketMode(session);

/**
 * One value's freshness: {state, chip, tone, value, closed}.
 *   state 'closed'  market closed, a value (or lastGood) known: chip CLOSED_CHIP, the value shown
 *   state 'old'     market closed and the value is from before the last session (lastSession 'YYYY-MM-DD'): "From Fri 13 Nov"
 *   state 'none'    nothing known (off-market: never "Loading", never STALE): value NOT_RECORDED
 *   state 'loading' in session, the first read is still out
 *   state 'stale'   in session, older than staleAfterS: "STALE · 3 min"
 *   state 'live'    in session and fresh: no chip
 * `value` = the current value (null when not known), `lastGood` = the last good one, `asOf` = when it was true.
 */
export type ValueFreshness = {state: string; chip: string; tone: string; value: unknown; closed: boolean};
export function valueFreshness({session, value = null, lastGood = null, loading = false, asOf = null, now = null, staleAfterS, lastSession = null}: {
  session?: unknown; value?: unknown; lastGood?: unknown; loading?: boolean; asOf?: unknown; now?: unknown; staleAfterS?: unknown;
  lastSession?: string | null} = {}): ValueFreshness {
  const has = (v: unknown): boolean => v !== null && v !== undefined && v !== '';
  const shown = has(value) ? value : has(lastGood) ? lastGood : null;
  if (marketClosed(session)) {
    if (!has(shown)) return {state: 'none', chip: '', tone: 'info', value: NOT_RECORDED, closed: true};
    const day = asOf !== null && asOf !== undefined ? istDateKey(asOf) : null;
    if (day && lastSession && day < lastSession) return {state: 'old', chip: `From ${dayWords(day)}`, tone: 'act', value: shown, closed: true};
    return {state: 'closed', chip: CLOSED_CHIP, tone: 'info', value: shown, closed: true};
  }
  if (loading && !has(shown)) return {state: 'loading', chip: '', tone: 'info', value: null, closed: false};
  // age.js infers its option shape from the defaults only (closed, stale): the read fields are passed as they are
  const age = ageOf({asOf, now, staleAfterS} as Parameters<typeof ageOf>[0]);
  if (has(shown) && age.state === 'stale') return {state: 'stale', chip: `STALE · ${coarseDuration(age.seconds)}`, tone: age.tone, value: shown, closed: false};
  return {state: has(shown) ? 'live' : 'none', chip: '', tone: 'info', value: has(shown) ? shown : NOT_RECORDED, closed: false};
}
