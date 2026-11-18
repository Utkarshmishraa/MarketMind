// UI refinement X5 (review of 16 Nov 2026): whether the market is closed, from the decisions service's session/mode
// answer the shell reads once (GET /api/ideas/session/mode; the shell hands it to every page through
// components/ui/EmptyState EmptySessionContext). Pure: no clock, weekday or holiday rule of its own; a session not read
// yet (null) or an unknown mode is never a guessed closed market. Used by lib/data-freshness.ts and the primitives.
const OFF_MARKET = new Set(['CLOSED', 'HOLIDAY']);

/** true when the session answer's mode says the market is closed (CLOSED / HOLIDAY). */
export function offMarketMode(session: unknown): boolean {
  const mode = session && typeof session === 'object' ? String((session as {mode?: unknown}).mode || '') : '';
  return OFF_MARKET.has(mode);
}
