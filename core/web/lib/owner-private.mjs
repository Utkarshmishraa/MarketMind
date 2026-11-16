// T-1981: the ONE front-door rule for the owner's personal trading data. Owner 16 Nov 2026: the owner and a tester
// (lib/host-guard.mjs accessRole) read it; a viewer or a role this code does not know (fail closed) gets
// 403 { detail: PRIVATE_LINE, private: true } on a browser read in PRIVATE_READS: the owner's own trading data and
// (T-3383) trade ideas with levels, AI trade notes and sizing. One list, one role check (seesOwnerTrades); a tester sees
// every page but System (components/shell/nav.js) and writes nothing (middleware.js).
// Applied in middleware.js only, never per page. Checks: tests/t1981-owner-private.test.js and
// tests/ops/test_t2508_front_door_privacy.py (every proxied read is private or classified public).
import { ROUTES } from './front-door.cjs';

export const PRIVATE_LINE = 'Your trades are private to the account owner.';
// T-3045: Ask MarketMind's facts about a contract carry the owner's position only when the web server marks the request as
// the owner's (middleware.js for a read, write-proxy-service for the ask). A browser's own copy is always removed; a
// request without the mark never reads the position (core/ideas/ask_contract.py, the same header name).
export const OWNER_READ_HEADER = 'x-marketmind-owner-read';

// T-2508 R2: the patterns live in the one route table (front-door-routes.json "private"), beside the proxy prefixes they
// name, so tests/ops/test_t2508_front_door_privacy.py can check every proxied service read against the same list.
const PRIVATE = ROUTES.private;

/** Reads refused for anyone but the owner and a tester: T-3383's trade ideas, AI notes and sizing, and the owner's own
 *  trading data as a whole (trades: personal
 *  positions / trades / prices / day KPIs, the journal, analytics, the account's day risk; ideas: the personal reads,
 *  day risk and budget, the desk AI's debrief; broker: holdings, orders and the Kite account reads). */
export const PRIVATE_READS = PRIVATE.refused.map(({pattern}) => new RegExp(pattern));

/** The roles that may see personal data: the owner and, owner 16 Nov 2026, a tester (a Tailscale login that is not the
 *  owner's); anything else (viewer, unknown) may not (fail closed). */
export const seesOwnerTrades = (role) => role === 'owner' || role === 'tester';

/** T-2498 (live 31 Oct: `/…/orchestrator/%70ersonal/summary` and `/…/%6Donitor` were served whole to a viewer): the path
 *  the backend will route, not the spelling the browser sent. The proxy passes the raw path and the service decodes
 *  it, so the rule is checked on the percent-decoded path (decoded until it no longer changes), with repeated and
 *  trailing slashes removed. null = a malformed encoding (the caller fails closed). */
export function canonicalPath(pathname) {
  let path = String(pathname || '');
  for (let i = 0; i < 5; i += 1) {
    let next;
    try { next = decodeURIComponent(path); } catch { return null; }
    if (next === path) break;
    path = next;
  }
  return path.replace(/\/{2,}/g, '/').replace(/(.)\/+$/, '$1');
}

/** A personal read as a whole (any spelling of it); a path that cannot be decoded is refused too (fail closed). */
export function privateReadRefused(pathname) {
  const path = canonicalPath(pathname);
  return path === null || PRIVATE_READS.some((re) => re.test(path));
}
