// T-397 must-fix 2 (trader review, 8 Oct 2026): Kite returns the one-time request token in the address
// (`?request_token=…&action=login&status=success`, kite.trade/docs/connect/v3/user/, read 8 Oct 2026; it lives "only
// a few minutes"). It is read ONCE, handed back to the caller to keep in memory, and removed from the address bar
// with history.replaceState straight away, so it never stays in the browser history, a bookmark, or the Referer of a
// later request. It is never displayed, copied or written to storage, and there is no paste fallback.
export const KITE_CALLBACK_PARAMS = ['request_token', 'action', 'status', 'type'];

/** Removes the Kite callback parameters from a search or hash string; other parameters are kept. */
export function stripKiteParams(text, leading) {
  const params = new URLSearchParams(String(text || '').replace(/^[?#]/, ''));
  for (const key of KITE_CALLBACK_PARAMS) params.delete(key);
  const rest = params.toString();
  return rest ? `${leading}${rest}` : '';
}

/**
 * Reads the request token and status from `win.location` (query, or the hash some flows use) and rewrites the address
 * without them. Returns {token, status}. Never throws; a failed replaceState is reported as `stripped: false`.
 */
export function consumeRequestToken(win = typeof window === 'undefined' ? null : window) {
  const loc = win?.location;
  if (!loc) return { token: '', status: '', stripped: true };
  const query = new URLSearchParams(String(loc.search || '').replace(/^\?/, ''));
  const hash = new URLSearchParams(String(loc.hash || '').replace(/^#/, ''));
  const token = String(query.get('request_token') || hash.get('request_token') || '').trim();
  const status = String(query.get('status') || hash.get('status') || '').trim();
  const touched = KITE_CALLBACK_PARAMS.some(k => query.has(k) || hash.has(k));
  if (!touched) return { token, status, stripped: true };
  const clean = `${loc.pathname || '/'}${stripKiteParams(loc.search, '?')}${stripKiteParams(loc.hash, '#')}`;
  try {
    win.history.replaceState(win.history.state ?? null, '', clean);
    return { token, status, stripped: true };
  } catch {
    return { token, status, stripped: false };
  }
}
