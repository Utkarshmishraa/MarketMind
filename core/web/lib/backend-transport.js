// Explicit contract mapping: browser calls the server (via this origin), never a broker.
// T-1598: every prefix, path and service URL comes from the one route table (lib/front-door-routes.json, read through
// lib/front-door.cjs). The browser always uses this origin's proxy prefixes /api/<service> (T-129, T-771; T-1575: the web
// app is the only published port; T-2508 R2: the prefix names the service); server-side code (SSR, route handlers) uses
// the internal service origin.
import { browserBase, proxyTarget, serverBackend, servicePath } from './front-door.cjs';

const isServer = () => typeof window === 'undefined';
// T-2681: what a caller puts before a service's own path: in the browser '' for ideas and trades (their own paths are
// /api/ideas/..., /api/trades/...) and /api/broker for the broker; on the server the internal origin
const baseUrl = (name) => (isServer() ? serverBackend(name) : browserBase(name));

export const serverBaseUrl = () => baseUrl('broker');
export const orchestratorBaseUrl = () => baseUrl('ideas');
export const trackerBaseUrl = () => baseUrl('trades');

export const isLoopbackHostname = (name) => ['localhost', '127.0.0.1', '[::1]', '::1'].includes(String(name || '').toLowerCase());

// Tailscale Serve is the trusted remote entry point for the Docker app. Its private HTTPS hostname is
// authenticated by the tailnet, so it gets the same app controls as loopback. Other remote hosts retain
// any non-local origin remains on same-origin API proxies; Tailscale Serve grants the owner full app controls.
export const isTailnetHostname = (name) => /^(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+ts\.net$/i.test(String(name || '').trim());
export const isTrustedAppHostname = (name) => isLoopbackHostname(name) || isTailnetHostname(name);

// A /api/<service>/<route> call: unchanged in the browser, the service's internal origin + its own path on the server
// (SSR); anything else is unchanged.
export function backendUrl(input) {
  if (typeof input !== 'string' || !isServer()) return input;
  const cut = input.indexOf('?');
  const pathname = cut < 0 ? input : input.slice(0, cut);
  const target = proxyTarget(pathname);
  if (!target) return input;
  const [service, rest] = target;
  return `${serverBackend(service)}${servicePath(service, rest)}${cut < 0 ? '' : input.slice(cut)}`;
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
    // T-2508 R2 / T-2681: the broker's account and Kite reads (accounts, active, Kite status), not every broker read
    if (init.signal || /stream|live-prices|market-state|(?:\/api\/broker|:\d+)\/(?:kite|accounts|active)(?:[/?]|$)|market\/indices/.test(String(url))) return fetcher(url, init);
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
