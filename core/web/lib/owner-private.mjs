// T-1981 (owner 26 Oct 2026: "testers must NOT see the owner's trades or P&L anywhere"): the ONE front-door rule for the
// owner's personal trading data. Anyone whose accessRole (lib/host-guard.mjs) is not 'owner' (tester, viewer, or a role
// this code does not know: fail closed) gets, on a browser read,
//   - 403 { detail: PRIVATE_LINE, private: true } for a read that is personal as a whole (PRIVATE_READS), or
//   - the read through the strip handler (app/api/private-read) for a mixed read (STRIPPED_READS): the backend body with
//     every personal row, position, P&L block and taken-trade link removed (stripPrivate).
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
const escapeRe = (text) => String(text).replace(/[.*+?^${}()|[\]\\/-]/g, '\\$&');

/** Reads that are the owner's own trading data as a whole: refused for anyone but the owner (trades: personal
 *  positions / trades / prices / day KPIs, the journal, analytics, the account's day risk; ideas: the personal reads,
 *  day risk and budget, the desk AI's debrief; broker: holdings, orders and the Kite account reads). */
export const PRIVATE_READS = PRIVATE.refused.map(({pattern}) => new RegExp(pattern));

/** Mixed ideas reads (ideas AND the owner's positions / personal alerts / taken-trade links): served stripped. */
export const STRIPPED_READS = [...PRIVATE.stripped];
const STRIPPED = new RegExp(`^${escapeRe(PRIVATE.stripped_base)}/((?:${STRIPPED_READS.map(escapeRe).join('|')})(?:/[^/]+)?)$`);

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

/** The strip handler path for a mixed read ('/api/private-read/monitor'), else null. */
export function privateStripPath(pathname) {
  const m = STRIPPED.exec(canonicalPath(pathname) ?? '');
  return m ? `/api/private-read/${m[1]}` : null;
}

// keys that carry the owner's positions, P&L or which ideas the owner took
const PRIVATE_ARRAYS = new Set(['active', 'positions', 'personal_positions', 'my_trades']);
const PRIVATE_DROP = new Set(['closed_today', 'personal_match', 'personal_match_basis', 'personal', 'taken', 'not_taken',
  'open_risk', 'your_trade',
  'held_overnight',   // T-3167: the owner's My strategy ideas held overnight
  'direction_exposure',   // T-3114: "you hold 2 bullish positions" on an idea row
  'exposure']);   // T-3114: the correlated-exposure block names held contracts (card_risk)

/** A row about the owner's own position: a PERSONAL_TRADE event, one naming a position or a held link. */
export function isPersonalRow(row) {
  if (!row || typeof row !== 'object' || Array.isArray(row)) return false;
  return String(row.category || '').toUpperCase() === 'PERSONAL_TRADE' || String(row.source || '').toUpperCase() === 'PERSONAL'
    || Boolean(row.position_id) || Boolean(row.held_link_id)
    // T-3144: the owner's own setups, as Test a setup: an idea or alert of a My strategy is his alone
    || Boolean(row.my_strategy) || String(row.family || '').startsWith('MY_') || Boolean(row.payload?.detail?.my_strategy);
}

/** The body without anything personal (a new value; the input is not changed). */
export function stripPrivate(value) {
  if (Array.isArray(value)) return value.filter((v) => !isPersonalRow(v)).map(stripPrivate);
  if (!value || typeof value !== 'object') return value;
  const out = {};
  for (const [key, v] of Object.entries(value)) {
    if (PRIVATE_ARRAYS.has(key)) { out[key] = Array.isArray(v) ? [] : null; continue; }
    if (PRIVATE_DROP.has(key)) continue;
    if (isPersonalRow(v)) { out[key] = null; continue; }
    out[key] = stripPrivate(v);
  }
  return out;
}
