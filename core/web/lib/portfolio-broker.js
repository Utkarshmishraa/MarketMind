// T-256 / FT-14: the Portfolio page must say what is actually true about the broker, not "No broker account" while
// Kite is connected. Two independent facts are combined: is a Kite session connected on this machine (the server
// /broker/kite/status), and did the holdings read succeed (the server /zerodha/holdings, via the same-origin proxy).
// Verified cause of the old message: the server's holdings sync (`holdings_sync_service.sync_holdings`) still requires an
// entry in the legacy broker-accounts list and returns "No broker account configured" before it looks at the Kite
// session, so holdings fail with 503 even though the session is connected. The state below shows both facts plainly.
// No numbers are invented: "unavailable" never becomes an empty portfolio.

// result = { ok, status, detail, rows } from getKiteHoldingsResult; kite = /broker/kite/status body or null when unreadable.
export function brokerHoldingsState(kite, result) {
  const connected = kite ? kite.connected === true : null;
  if (result?.ok) {
    const count = Array.isArray(result.rows) ? result.rows.length : 0;
    return { tone: 'good', state: 'holdings-ok', connected: connected !== false,
      title: count ? `Kite holdings available (${count})` : 'Kite returned no holdings',
      detail: count ? 'Read from your Kite account. This table below is your own imported list; it is separate.' : 'The Kite account has no equity holdings, or none were returned.' };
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
      detail: 'Log in to Kite from Settings to read holdings. Until then the table shows only holdings you imported yourself.' };
  }
  return { tone: 'warn', state: 'unknown', connected: null,
    title: 'Kite connection could not be checked',
    detail: reason || 'The MarketMind server did not answer the connection check.' };
}
