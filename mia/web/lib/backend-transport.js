// Explicit contract mapping: browser calls the server (via this origin), never a broker.
// T-1598: every prefix, path and service URL comes from the one route table (lib/front-door-routes.json, read through
// lib/front-door.cjs). The browser always uses this origin's proxy prefixes (T-129, T-771; T-1575: the web app is the
// only published port); server-side code (SSR, route handlers) uses the internal service origin.
import { DESK_FRAME, proxyPrefix, serverApiPath, serverBackend } from './front-door.cjs';

const isServer = () => typeof window === 'undefined';
const baseUrl = (name) => (isServer() ? serverBackend(name) : proxyPrefix(name));

export const serverBaseUrl = () => baseUrl('server');
export const orchestratorBaseUrl = () => baseUrl('orchestrator');
export const trackerBaseUrl = () => baseUrl('tracker');

export const isLoopbackHostname = (name) => ['localhost', '127.0.0.1', '[::1]', '::1'].includes(String(name || '').toLowerCase());

// Tailscale Serve is the trusted remote entry point for the Docker app. Its private HTTPS hostname is
// authenticated by the tailnet, so it gets the same app controls as loopback. Other remote hosts retain
// any non-local origin remains on same-origin API proxies; Tailscale Serve grants the owner full app controls.
export const isTailnetHostname = (name) => /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(String(name || '').trim());
export const isTrustedAppHostname = (name) => isLoopbackHostname(name) || isTailnetHostname(name);

// The Orchestrator dashboard: always the framed Desk page on this origin (T-771; the route table's desk_frame.page).
export function orchestratorDashboardUrl(location) {
  return `${location?.origin || ''}${DESK_FRAME.page}`;
}

// A browser /api/<domain>/* call goes to the server under base (the route table's server_api); anything else is unchanged.
export function backendUrl(input, base) {
  if (typeof input !== 'string') return input;
  const path = serverApiPath(input);
  return path === null ? input : `${base}${path}`;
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
