// T-2507 wave 1 (audit M1); T-2514: the Kite login WORDS of the web app: the Kite Connect docs fact (a login ends at
// 06:00 IST the next day) and "06:00 today / tomorrow". The Kite login STATE is computed once, on the server
// (core/ideas/header_facts.py kite_item, served in the board's header.readiness and read by lib/readiness.ts kiteItem):
// the header chip (shell/market-panel.js), System › Health and the Kite tab (settings kiteTabView) only word it.
// Kite Connect: "The access token ... expires at 6 AM on the next day" (https://kite.trade/docs/connect/v3/user/, read
// 8 Oct 2026). A broker fact, not an exchange timing, so it is not in session_schedule.yaml. Pure; no imports beyond the
// calendar, so the shell reads it without shipping any page model. Decision support only: nothing here logs in.
import {addDays, hm, istNow} from './market-calendar.js';

export const KITE_TOKEN = Object.freeze({
  expiresAt: '06:00',
  url: 'https://kite.trade/docs/connect/v3/user/',
  read: '8 Oct 2026',
  source: 'kite.trade/docs/connect/v3/user/',
});

/** "06:00 tomorrow", or "06:00 today" before 06:00 IST (a login from yesterday still runs until 06:00 today). */
export function kiteValidUntil(now?: unknown): string {
  const clock = istNow(now);
  const end = hm(KITE_TOKEN.expiresAt);
  if (!clock || end === null) return `${KITE_TOKEN.expiresAt} the next day`;
  return clock.minutes < end ? `${KITE_TOKEN.expiresAt} today` : `${KITE_TOKEN.expiresAt} tomorrow`;
}

type OpenPhase = {overnight?: boolean; next?: string | null; date?: string | null; times?: {open?: number | null}} | null;

/** T-4277 (live review 20 Nov 2026, 04:00: "Kite A ✓ B ✓ until 06:00" in green, three hours before the 09:15 open): true
 *  when the login's end (the next 06:00 IST) falls before the next session open, so live prices and positions stop until the
 *  owner logs in again. The next open is today's (overnight) or the phase's next session day, at the open time of the
 *  served schedule (`phase.times.open`, minutes). Unknown phase: false (nothing to claim). */
export function kiteEndsBeforeOpen(now?: unknown, phase?: OpenPhase): boolean {
  const clock = istNow(now);
  const end = hm(KITE_TOKEN.expiresAt);
  const open = phase?.times?.open;
  const openDate = phase?.overnight ? phase.date : phase?.next;
  if (!clock || end === null || !phase || typeof open !== 'number' || !Number.isFinite(open) || !openDate) return false;
  const endDate = clock.minutes < end ? clock.date : addDays(clock.date, 1);
  return endDate < openDate || (endDate === openDate && end < open);
}

/** The plain-words warning for that case. */
export const kiteEndsWords = () => `Kite logins end at ${KITE_TOKEN.expiresAt}: live prices and positions stop until you log in again`;
