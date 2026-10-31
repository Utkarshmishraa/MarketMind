// T-394.2 status strip model (pure; unit-tested). T-2507: the session state is lib/session-phase.js shellPhase and the
// Kite login state the server's kite item (T-2514, lib/readiness.js kiteItem); this file has the strip's small shared words:
//   - the countdown from the Orchestrator's session mode (GET /api/orchestrator/session/mode) and the browser clock;
//   - the phase chip's short form, the tab title, and the "No orders" line of the ? menu (a constant, not a status).
import {ageText} from '@/lib/ist-format';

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

/** T-2122 / T-2507 (design 8.1): the one fixed fact that is not a status, in the header's ? menu (it left the strip). */
export const NO_ORDERS_LINE = 'No orders: MarketMind is decision support only and never places, changes or cancels an order.';

/** T-607: the phase pill's short form for the one-row header (the head of the label, e.g. "IN SESSION", "NO CALENDAR"). */
export const phaseShort = (phase) => String(phase?.label || '').split(' · ')[0];

/** The browser tab title: "Page · MarketMind". */
export const tabTitle = (pageName) => (pageName ? `${pageName} · MarketMind` : 'MarketMind');
