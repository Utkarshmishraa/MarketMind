// T-256 / FT-14: the Portfolio page must say what is actually true about the broker, not "No broker account" while
// Kite is connected. Two independent facts are combined: is a Kite session connected on this machine (the server
// /kite/status), and did the holdings read succeed (the server /zerodha/holdings, via the same-origin proxy).
// Verified cause of the old message: the server's holdings sync (`holdings_sync_service.sync_holdings`) still requires an
// entry in the legacy broker-accounts list and returns "No broker account configured" before it looks at the Kite
// session, so holdings fail with 503 even though the session is connected. The state below shows both facts plainly.
// No numbers are invented: "unavailable" never becomes an empty portfolio.

/** The /kite/status body (null when it could not be read). */
export type KiteStatus = {connected?: unknown} | null | undefined;
/** What getKiteHoldingsResult answers. */
export type HoldingsResult = {ok?: boolean; status?: number | string | null; detail?: unknown; rows?: unknown} | null | undefined;
export type BrokerHoldingsState = {
  tone: 'good' | 'warn' | 'neutral';
  state: 'holdings-ok' | 'holdings-unavailable' | 'not-connected' | 'unknown';
  connected: boolean | null;
  title: string;
  detail: string;
};

export function brokerHoldingsState(kite: KiteStatus, result: HoldingsResult): BrokerHoldingsState {
  const connected = kite ? kite.connected === true : null;
  if (result?.ok) {
    const count = Array.isArray(result.rows) ? result.rows.length : 0;
    return { tone: 'good', state: 'holdings-ok', connected: connected !== false,
      title: count ? `Kite holdings available (${count})` : 'Kite returned no holdings',
      detail: count ? 'Read from your Kite account (read-only).' : 'The Kite account has no equity holdings, or none were returned.' };
  }
  const reason = String(result?.detail || '').trim();
  if (connected === true) {
    return { tone: 'warn', state: 'holdings-unavailable', connected: true,
      title: 'Kite is connected, but holdings could not be read',
      detail: reason || `The holdings request failed (${result?.status || 'no response'}).` };
  }
  if (connected === false) {
    return { tone: 'neutral', state: 'not-connected', connected: false,
      title: 'Kite is not connected on this machine',
      detail: 'Log in to Kite from Settings to read holdings.' };
  }
  return { tone: 'warn', state: 'unknown', connected: null,
    title: 'Kite connection could not be checked',
    detail: reason || 'The MarketMind server did not answer the connection check.' };
}
