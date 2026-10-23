// Explicit contract mapping: browser calls the server (via this origin), never a broker.

// T-129 same-origin routing. Browser REST calls go to these prefixes on the client's own origin and
// next.config.js rewrites them to the internal server/Orchestrator URLs, so no browser REST call
// targets :8000/:8001 directly. Keep these strings in sync with next.config.js.
export const SERVER_PROXY_PATH = '/mia-backend/server';
export const ORCHESTRATOR_PROXY_PATH = '/mia-backend/orchestrator';
export const TRACKER_PROXY_PATH = '/mia-backend/tracker';

const trimSlash = (url) => String(url).replace(/\/$/, '');
const isServer = () => typeof window === 'undefined';

// Server-side code (SSR, route handlers) cannot use a relative URL: it uses the internal service URL.
// An explicit NEXT_PUBLIC_* override always wins (direct access, e.g. for a split deployment).
// NEXT_PUBLIC_* names must stay literal so Next inlines them into the browser bundle.
export function serverBaseUrl() {
  if (process.env.NEXT_PUBLIC_AI_BASE_URL) return trimSlash(process.env.NEXT_PUBLIC_AI_BASE_URL);
  if (isServer()) return trimSlash(process.env.AI_BASE_URL || `http://127.0.0.1:${process.env.AI_PORT || '8000'}`);
  return SERVER_PROXY_PATH;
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

export const isLoopbackHostname = (name) => ['localhost', '127.0.0.1', '[::1]', '::1'].includes(String(name || '').toLowerCase());

// Tailscale Serve is the trusted remote entry point for the Docker app. Its private HTTPS hostname is
// authenticated by the tailnet, so it gets the same app controls as loopback. Other remote hosts retain
// any non-local origin remains on same-origin API proxies; Tailscale Serve grants the owner full app controls.
export const isTailnetHostname = (name) => /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(String(name || '').trim());
export const isTrustedAppHostname = (name) => isLoopbackHostname(name) || isTailnetHostname(name);

// Streams use the same-origin proxy everywhere; an EventSource reconnects when the proxy closes it. T-771: Docker
// publishes only the client port, so the old direct :8000 URL on loopback never connected (WebSockets then report
// 'closed' and the page polls). NEXT_PUBLIC_AI_BASE_URL still opts into a direct server URL.
export function serverStreamBaseUrl(location = isServer() ? null : window.location) {
  if (process.env.NEXT_PUBLIC_AI_BASE_URL) return trimSlash(process.env.NEXT_PUBLIC_AI_BASE_URL);
  if (!location) return serverBaseUrl();
  return SERVER_PROXY_PATH;
}

// The Orchestrator dashboard: always through this origin (T-771: on Docker the direct :8001 frame was blank on
// localhost, because only the client port is published). NEXT_PUBLIC_ORCHESTRATOR_URL still opts into a direct URL.
export const ORCHESTRATOR_DASHBOARD_PATH = '/orchestrator-ui';
export function orchestratorDashboardUrl(location) {
  if (process.env.NEXT_PUBLIC_ORCHESTRATOR_URL) return trimSlash(process.env.NEXT_PUBLIC_ORCHESTRATOR_URL);
  if (location?.origin) return `${location.origin}${ORCHESTRATOR_DASHBOARD_PATH}`;
  return 'http://127.0.0.1:8001';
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
    // Streaming, caller-cancellable requests, and live market snapshots do not share a transport response cache.
    // React Query owns the market/indices cache so its refresh and polling requests reach the source.
    if (init.signal || /stream|live-prices|market-state|broker\/|market\/indices/.test(String(url))) return fetcher(url, init);
    const key = String(url);
    const hit = cache.get(key);
    if (hit && Date.now() - hit.at < 15000) return hit.response.clone();
    // T-1564: a conditional read (If-None-Match) shares an in-flight request only with reads naming the same tag, so a
    // 304 never reaches a caller that holds no body to reuse
    const inm = typeof init.headers?.get === 'function' ? init.headers.get('if-none-match') : init.headers?.['If-None-Match'];
    const flight = inm ? `${key}\u0000${inm}` : key;
    if (!pending.has(flight)) {
      const task = fetcher(url, init).then(response => {
        if (response.ok && typeof response.clone === 'function' && (response.headers?.get('content-type') || '').includes('application/json')) {
          cache.set(key, {at: Date.now(), response: response.clone()});
          while (cache.size > maxEntries) cache.delete(cache.keys().next().value);
        }
        return response;
      }).finally(() => pending.delete(flight));
      pending.set(flight, task);
    }
    const response = await pending.get(flight);
    return typeof response.clone === 'function' ? response.clone() : response;
  };
}
