// T-1981 (owner 26 Oct 2026: "testers must NOT see the owner's trades or P&L anywhere"): the ONE front-door rule for the
// owner's personal trading data. Anyone whose accessRole (lib/host-guard.mjs) is not 'owner' (tester, viewer, or a role
// this code does not know: fail closed) gets, on a browser read,
//   - 403 { detail: PRIVATE_LINE, private: true } for a read that is personal as a whole (PRIVATE_READS), and
//   - T-3383: 403 { detail: OWNER_ONLY_LINE, private: true } for a trade idea, an AI trade note or sizing, any method
//     (OWNER_ONLY_READS). The T-1981 strip handler (app/api/private-read) went with it: every read it stripped is an
//     idea read, so it is refused whole.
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

/** Reads that are the owner's own trading data as a whole: refused for anyone but the owner (trades: personal
 *  positions / trades / prices / day KPIs, the journal, analytics, the account's day risk; ideas: the personal reads,
 *  day risk and budget, the desk AI's debrief; broker: holdings, orders and the Kite account reads). */
export const PRIVATE_READS = PRIVATE.refused.map(({pattern}) => new RegExp(pattern));

/** T-3383 (compliance: owner 30 Oct no public broadcast; SEBI RA review 12 Nov): trade ideas with levels, AI trade notes
 *  and position sizing, refused for anyone but the owner (front-door-routes.json private.owner_only). */
export const OWNER_ONLY_READS = PRIVATE.owner_only.map(({pattern}) => new RegExp(pattern));
export const OWNER_ONLY_LINE = 'Trade ideas, AI notes and sizing are for the account owner only.';
const SERVICE_WRITE = /^\/api\/service-write\/(broker|ideas|trades)(\/.*)?$/;

/** The role that may see personal data; anything else (tester, viewer, unknown) may not. */
export const seesOwnerTrades = (role) => role === 'owner';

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

/** An idea, AI note or sizing request (any method, any spelling: percent-encoded, doubled slashes, or the write proxy's
 *  /api/service-write/<service>/... address of the same route); an undecodable path is refused too (fail closed). */
export function ownerOnlyRefused(pathname) {
  const path = canonicalPath(pathname);
  if (path === null) return true;
  const write = SERVICE_WRITE.exec(path);
  const address = write ? `/api/${write[1]}${write[2] || ''}` : path;
  return OWNER_ONLY_READS.some((re) => re.test(address));
}
