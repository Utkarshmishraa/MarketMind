// T-1190: which proxied paths are backend writes, and where middleware.js sends them (edge-safe: no Node APIs).
// The browser's writes to decisions (/api/ideas), trades (/api/trades) and server (/api/broker) are rewritten to the Node route
// /api/service-write/<backend>/<path>, which attaches the service token server-side. Reads keep next.config.js rewrites.
// T-1575: every prefix comes from the one route table (lib/front-door-routes.json).
import { proxyTarget } from './front-door.cjs';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

// T-1768: asking the AI is not a trading write, so a viewer (the phone over Tailscale) may still ask a question.
// T-1768 fix 25 Oct: the Kite login completion is allowed too - Kite returns to the registered (Tailscale) address and the step
// only works with Kite's one-time request token, so it cannot change a trade or a decision.
// T-2450: Ask MarketMind (POST /api/ideas/ask) is asking the AI too: facts and a checked explanation, no write.
// T-2458: and its streamed form (POST /api/ideas/ask/stream), the same answer sentence by sentence.
const VIEW_ONLY_ALLOWED = /\/(?:api\/ideas\/desk\/ai\/ask|api\/ideas\/ask(?:\/stream)?|knowledge\/ask|broker\/kite\/complete)$/;
const SERVICE_WRITE_ROUTE = /^\/api\/service-write(?:\/|$)/;

/** T-1768: a write a viewer may not send (any service write, also straight to /api/service-write, except asking the AI). */
export function viewOnlyRefused(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return false;
  const path = String(pathname || '');
  if (VIEW_ONLY_ALLOWED.test(path)) return false;
  return SERVICE_WRITE_ROUTE.test(path) || serviceWritePath(method, path) !== null;
}

export function serviceWritePath(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return null;
  const path = String(pathname || '');
  const proxied = proxyTarget(path);
  return proxied ? `/api/service-write/${proxied[0]}/${proxied[1]}` : null;
}
