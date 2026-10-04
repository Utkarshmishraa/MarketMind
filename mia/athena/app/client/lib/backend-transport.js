// Explicit contract mapping: browser calls Athena (via this origin), never a broker.

// T-129 same-origin routing. Browser REST calls go to these prefixes on the client's own origin and
// next.config.js rewrites them to the internal Athena/Orchestrator URLs, so no browser REST call
// targets :8000/:8001 directly. Keep these strings in sync with next.config.js.
export const ATHENA_PROXY_PATH = '/mia-backend/athena';
export const ORCHESTRATOR_PROXY_PATH = '/mia-backend/orchestrator';
export const TRACKER_PROXY_PATH = '/mia-backend/tracker';

const trimSlash = (url) => String(url).replace(/\/$/, '');
const isServer = () => typeof window === 'undefined';

// Server-side code (SSR, route handlers) cannot use a relative URL: it uses the internal service URL.
// An explicit NEXT_PUBLIC_* override always wins (direct access, e.g. for a split deployment).
// NEXT_PUBLIC_* names must stay literal so Next inlines them into the browser bundle.
export function athenaBaseUrl() {
  if (process.env.NEXT_PUBLIC_AI_BASE_URL) return trimSlash(process.env.NEXT_PUBLIC_AI_BASE_URL);
  if (isServer()) return trimSlash(process.env.AI_BASE_URL || `http://127.0.0.1:${process.env.AI_PORT || '8000'}`);
  return ATHENA_PROXY_PATH;
}

export function orchestratorBaseUrl() {
  if (process.env.NEXT_PUBLIC_ORCHESTRATOR_URL) return trimSlash(process.env.NEXT_PUBLIC_ORCHESTRATOR_URL);
  if (isServer()) return trimSlash(process.env.ORCHESTRATOR_URL || `http://127.0.0.1:${process.env.ORCHESTRATOR_PORT || '8001'}`);
  return ORCHESTRATOR_PROXY_PATH;
}

export function trackerBaseUrl() {
  if (process.env.NEXT_PUBLIC_TRACKER_URL) return trimSlash(process.env.NEXT_PUBLIC_TRACKER_URL);
  if (isServer()) return trimSlash(process.env.TRACKER_URL || `http://127.0.0.1:${process.env.TRACKER_PORT || '8002'}`);
  return TRACKER_PROXY_PATH;
}

// Streams (SSE, WebSocket) stay direct to Athena: the Next proxy times out long-lived connections.
export function athenaStreamBaseUrl() {
  if (process.env.NEXT_PUBLIC_AI_BASE_URL) return trimSlash(process.env.NEXT_PUBLIC_AI_BASE_URL);
  if (isServer()) return athenaBaseUrl();
  return `${window.location.protocol}//${window.location.hostname}:${process.env.NEXT_PUBLIC_AI_PORT || '8000'}`;
}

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
