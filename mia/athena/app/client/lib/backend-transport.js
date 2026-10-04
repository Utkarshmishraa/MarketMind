// Explicit contract mapping: browser calls Athena directly, never a broker.
const DOMAINS = /^(news|sources|ai|knowledge|finance|zerodha|research|tickers|stocks|broker|portfolio|orders|audit|settings|ledger-maintenance)(\/|\?|$)/;
export function backendUrl(input, base) {
  if (typeof input !== 'string' || !input.startsWith('/api/')) return input;
  const path = input.slice(5);
  if (path.startsWith('backtest/')) return `${base}/wealth/${path}`;
  return DOMAINS.test(path) ? `${base}/${path}` : input;
}

export function createReadTransport(fetcher, maxEntries = 100) {
  const cache = new Map(), pending = new Map();
  return async (url, init = {}) => {
    const method = (init.method || 'GET').toUpperCase();
    if (method !== 'GET') {
      cache.clear();
      return fetcher(url, init);
    }
    // Streaming and caller-cancellable requests do not share a response body.
    if (init.signal || /stream|live-prices|market-state|broker\//.test(String(url))) return fetcher(url, init);
    const key = String(url);
    const hit = cache.get(key);
    if (hit && Date.now() - hit.at < 15000) return hit.response.clone();
    if (!pending.has(key)) {
      const task = fetcher(url, init).then(response => {
        if (response.ok && typeof response.clone === 'function' && (response.headers?.get('content-type') || '').includes('application/json')) {
          cache.set(key, {at: Date.now(), response: response.clone()});
          while (cache.size > maxEntries) cache.delete(cache.keys().next().value);
        }
        return response;
      }).finally(() => pending.delete(key));
      pending.set(key, task);
    }
    const response = await pending.get(key);
    return typeof response.clone === 'function' ? response.clone() : response;
  };
}
