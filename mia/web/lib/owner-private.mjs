// T-1981 (owner 26 Oct 2026: "testers must NOT see the owner's trades or P&L anywhere"): the ONE front-door rule for the
// owner's personal trading data. Anyone whose accessRole (lib/host-guard.mjs) is not 'owner' (tester, viewer, or a role
// this code does not know: fail closed) gets, on a browser read,
//   - 403 { detail: PRIVATE_LINE, private: true } for a read that is personal as a whole (PRIVATE_READS), or
//   - the read through the strip handler (app/api/private-read) for a mixed read (STRIPPED_READS): the backend body with
//     every personal row, position, P&L block and taken-trade link removed (stripPrivate).
// Applied in middleware.js only, never per page. Checks: tests/t1981-owner-private.test.js.

export const PRIVATE_LINE = 'Your trades are private to the account owner.';

const ORCH = '/mia-backend/orchestrator/api/orchestrator';

/** Reads that are the owner's own trading data as a whole: refused for anyone but the owner. */
export const PRIVATE_READS = [
  // trades service: personal positions / trades / prices / day KPIs, the journal, analytics of personal trades, the
  // account's day risk
  /^\/mia-backend\/tracker\/api\/tracker\/(?:personal|analytics|manual-trades|risk-day)(?:\/|$)/,
  // decisions service: the personal reads, the account's day risk (alert bar "Open 2 · risk ₹… at stops") and budget
  /^\/mia-backend\/orchestrator\/api\/orchestrator\/(?:personal|risk-day|risk-budget)(?:\/|$)/,
  // T-2498: the desk AI's session debrief is written from the owner's own trades (Trade Tracker summary)
  /^\/mia-backend\/orchestrator\/api\/orchestrator\/desk\/ai\/debrief(?:\/|$)/,
  // server: holdings, orders and the broker account reads (both the /api/<domain> and the proxy spelling)
  /^(?:\/mia-backend\/server|\/api)\/(?:portfolio|orders)(?:\/|$)/,
  /^(?:\/mia-backend\/server|\/api)\/zerodha\/(?:positions|holdings|orders|trades|margins|funds|profile)(?:\/|$)/,
];

/** Mixed decisions reads (ideas AND the owner's positions / personal alerts / taken-trade links): served stripped. */
export const STRIPPED_READS = ['monitor', 'inbox', 'alerts', 'alerts/history', 'session-outcomes', 'day-review'];
const STRIPPED = new RegExp(`^${ORCH.replace(/[/.-]/g, '\\$&')}/((?:${STRIPPED_READS.map((p) => p.replace(/\//g, '\\/')).join('|')})(?:/[^/]+)?)$`);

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
  'open_risk', 'your_trade']);

/** A row about the owner's own position: a PERSONAL_TRADE event, one naming a position or a held link. */
export function isPersonalRow(row) {
  if (!row || typeof row !== 'object' || Array.isArray(row)) return false;
  return String(row.category || '').toUpperCase() === 'PERSONAL_TRADE' || String(row.source || '').toUpperCase() === 'PERSONAL'
    || Boolean(row.position_id) || Boolean(row.held_link_id);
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
