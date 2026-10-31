import {ageSeconds, ageText, istClock as formatIstClock, timestampAge} from '@/lib/ist-format';
// T-394.2 status strip model (pure; unit-tested). T-2507 wave 1: the session state is lib/session-phase.js shellPhase and
// the Kite login state lib/kite-state.js kiteState (the one reader of each); this file words them for the strip:
//   - the countdown from the Orchestrator's session mode (GET /api/orchestrator/session/mode) and the browser clock;
//   - the Kite pill: the login state plus the age of the oldest index quote against the one stale limit.
import {hmText} from '@/lib/market-calendar';
import {KITE_TOKEN, kiteState} from '@/lib/kite-state';

/**
 * Countdown to the server's next boundary: the server's opens_in/closes_in seconds less the time since it was read.
 * The browser clock is used here only. null when the server gave no boundary.
 */
export function countdown(server, serverAt, now) {
  if (!server || !Number.isFinite(serverAt)) return null;
  const elapsed = Math.max(0, Math.floor((now - serverAt) / 1000));
  const pick = (v) => (Number.isFinite(v) ? Math.max(0, v - elapsed) : null);
  const opens = pick(server.opens_in_seconds);
  if (opens !== null) return {kind: 'opens', seconds: opens, text: `opens in ${ageText(opens)}`};
  const closes = pick(server.closes_in_seconds);
  if (closes !== null) return {kind: 'closes', seconds: closes, text: `${server.session === 'CLOSING_AUCTION' ? 'F&O closes' : 'continuous session ends'} in ${ageText(closes)}`};
  return null;
}

const AFTER = new Set(['CLOSED', 'HOLIDAY', 'EARLY', 'PREOPEN']);

/** The oldest of a list of ISO stamps (the strip shows the oldest index quote: a newest one would hide a stale one). */
export function oldestStamp(stamps) {
  let best = null, bestT = Infinity;
  for (const s of stamps || []) { const t = Date.parse(s); if (Number.isFinite(t) && t < bestT) { best = s; bestT = t; } }
  return best;
}

/** HH:MM in IST for an ISO time, or null (T-839). */
const istClock = iso => formatIstClock(iso) || null;

/**
 * The Kite pill: the one login state (lib/kite-state.js) in the strip's words, with the oldest index quote's age.
 * `kite` = the Kite status booleans (undefined while checking, null when unreadable); `machine` = 'live' | 'dev' | null;
 * `stamps` = index quote timestamps.
 */
export function kiteView({kite, machine, phase, stamps, staleSeconds, now}) {
  const k = kiteState({kite, machine, now});
  if (k.state === 'dev') return {text: 'dev PC · never logs in to Kite', short: 'dev PC · no Kite', tone: 'info', kind: 'dev'};
  if (k.state === 'checking') return {text: 'Kite …', short: 'Kite …', tone: 'info', kind: 'checking'};
  if (k.state === 'unreadable') return {text: 'Kite status unreadable', short: 'Kite status unreadable', tone: 'action', kind: 'unknown'};
  if (k.state === 'connected') {
    const oldest = oldestStamp(stamps);
    const age = oldest ? ageSeconds(oldest, now) : null;
    const reading = timestampAge(oldest, now);
    const skew = reading.title ? {title: reading.title} : {};
    const pid = phase?.id;
    const since = istClock(k.since);
    const connected = reading.title ? `Kite · ${ageText(age)}` : since ? `Kite connected · ${since}` : 'Kite connected';
    if (phase?.afterClose || pid === 'CLOSED' || pid === 'POST_MARKET') {
      // T-913: the F&O close of the day's schedule era (15:40 since 3 Aug 2026), never the old constant 15:30
      const close = Array.isArray(phase?.times?.foCont) ? hmText(phase.times.foCont[1]) : '';
      return close
        ? {text: `Kite logged in · closed · last ${close}`, short: connected, tone: 'info', kind: 'closed', age, ...skew}
        : {text: 'Kite logged in · closed · close time not known (session schedule unread)', short: connected, tone: 'info', kind: 'closed', age, ...skew};
    }
    if (age === null) return {text: 'Kite logged in · quote age unavailable', short: connected, tone: 'info', kind: 'ok'};
    if (pid === 'AUCTION') return {text: 'Kite logged in · quotes frozen (auction)', short: connected, tone: 'info', kind: 'frozen', age, ...skew};
    if (AFTER.has(pid)) {
      const when = pid === 'EARLY' || pid === 'PREOPEN' ? 'before the open' : 'market closed';
      return {text: `Kite logged in · last quotes ${ageText(age)} old (${when})`, short: connected, tone: 'info', kind: 'closed', age, ...skew};
    }
    const limit = Number.isFinite(staleSeconds) && staleSeconds > 0 ? staleSeconds : null;
    if (limit === null) return {text: `Kite logged in · quotes ${ageText(age)} · stale limit unavailable`, short: `Kite · ${ageText(age)} · limit unavailable`, tone: 'action', kind: 'stale', age, ...skew};
    if (age > limit) return {text: `Kite logged in · quotes ${ageText(age)} · STALE (over ${limit} s)`, short: `Kite STALE ${ageText(age)}`, tone: 'action', kind: 'stale', age, ...skew};
    // T-839 (owner 16 Oct): the short chip counted the index-quote age (2-15 s, reset by every poll), which read as a
    // connection timer restarting on each page; with the login time known it shows that instead, steady across pages.
    if (since) return {text: `Kite connected · ${since} IST · quotes ${ageText(age)}`, short: connected, tone: 'ok', kind: 'ok', age, since, ...skew};
    return {text: `Kite connected · quotes ${ageText(age)}`, short: connected, tone: 'ok', kind: 'ok', age, ...skew};
  }
  if (k.state === 'unverified') return {text: 'Kite unverified (Kite unreachable)', short: 'Kite unverified', tone: 'action', kind: 'unverified'};
  if (k.state === 'expired') {
    const live = phase && !['CLOSED', 'HOLIDAY', 'UNVERIFIED'].includes(phase.id);
    return {text: `Kite token expired at ${KITE_TOKEN.expiresAt} next day · log in on the live PC`, short: `Kite: log in (expired ${KITE_TOKEN.expiresAt})`, tone: live ? 'critical' : 'action', kind: 'expired'};
  }
  return {text: 'Kite not logged in · log in on the live PC', short: 'Kite not logged in', tone: 'action', kind: 'none'};
}

/** T-2122 (owner 28 Oct 2026): the SHADOW / PAPER / ALERT trading mode is deleted. The chip says the one fixed fact,
 *  true by construction (no order code; Kite read-only allowlist); nothing is read for it. */
export const NO_ORDERS_CHIP = Object.freeze({text: 'No orders', full: 'Decision support only: MarketMind never places orders.', tone: 'info'});

/** T-607: the phase pill's short form for the one-row header (the head of the label, e.g. "IN SESSION", "NO CALENDAR"). */
export const phaseShort = (phase) => String(phase?.label || '').split(' · ')[0];

/** The browser tab title: "Page · MarketMind". */
export const tabTitle = (pageName) => (pageName ? `${pageName} · MarketMind` : 'MarketMind');
