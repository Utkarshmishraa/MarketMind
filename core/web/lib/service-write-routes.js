// T-1190: which proxied paths are backend writes, and where middleware.js sends them (edge-safe: no Node APIs).
// The browser's writes to decisions (/api/ideas), trades (/api/trades) and server (/api/broker) are rewritten to the Node route
// /api/service-write/<backend>/<path>, which attaches the service token server-side. Reads keep next.config.js rewrites.
// T-1575: every prefix comes from the one route table (lib/front-door-routes.json).
import { proxyTarget } from './front-door.cjs';
import { canonicalPath } from './owner-private.mjs';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

// T-1768: asking the AI is not a trading write, so a viewer (the phone over Tailscale) may still ask a question.
// T-1768 fix 25 Oct: the Kite login completion is allowed too - Kite returns to the registered (Tailscale) address and the step
// only works with Kite's one-time request token, so it cannot change a trade or a decision.
// T-2450: Ask MarketMind (POST /api/ideas/ask) is asking the AI too: facts and a checked explanation, no write.
// T-2458: and its streamed form (POST /api/ideas/ask/stream), the same answer sentence by sentence.
// T-2681: the browser address (/api/ideas/ask) or its write-proxy form (/api/service-write/ideas/ask), the same endpoints.
const VIEW_ONLY_ALLOWED = /\/(?:(?:api|service-write)\/ideas\/(?:desk\/ai\/ask|ask(?:\/stream)?)|knowledge\/ask|broker\/kite\/complete)$/;
const SERVICE_WRITE_ROUTE = /^\/api\/service-write(?:\/|$)/;
const API_ROUTE = /^\/api(?:\/|$)/i;

/** T-1768: a write a viewer may not send. Committee review 13 Nov 2026 (security P1, action 3): deny by default - every
 *  non-GET to any /api route (a route handler such as /api/kite/credentials too, not only the proxied paths and
 *  /api/service-write), except the named view-only writes above (asking the AI, the Kite login completion). */
export function viewOnlyRefused(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return false;
  const path = String(pathname || '');
  if (VIEW_ONLY_ALLOWED.test(path)) return false;
  // a percent-encoded or doubled-slash spelling of an /api path is still an /api path; an undecodable one is refused
  const canonical = canonicalPath(path);
  return canonical === null || API_ROUTE.test(canonical) || SERVICE_WRITE_ROUTE.test(path) || serviceWritePath(method, path) !== null;
}

export function serviceWritePath(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return null;
  const path = String(pathname || '');
  const proxied = proxyTarget(path);
  // T-2681: POST /api/trades (the service's own root route) has no rest: /api/service-write/trades ([[...path]] route)
  return proxied ? `/api/service-write/${proxied[0]}${proxied[1] ? `/${proxied[1]}` : ''}` : null;
}
