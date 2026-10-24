// T-1190: which proxied paths are backend writes, and where middleware.js sends them (edge-safe: no Node APIs).
// The browser's writes to decisions (/mia-backend/orchestrator and the same-origin /api/orchestrator|operations|market|providers),
// trades (/mia-backend/tracker) and server (/mia-backend/server) are rewritten to the Node route
// /api/service-write/<backend>/<path>, which attaches the service token server-side. Reads keep next.config.js rewrites.
// T-1575: every prefix comes from the one route table (lib/front-door-routes.json).
import { DESK_API_PATH, proxyTarget } from './front-door.cjs';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

// T-1768: asking the AI is not a trading write, so a viewer (the phone over Tailscale) may still ask a question.
const VIEW_ONLY_ALLOWED = /\/(?:api\/orchestrator\/desk\/ai|knowledge)\/ask$/;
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
  if (proxied) return `/api/service-write/${proxied[0]}/${proxied[1]}`;
  if (DESK_API_PATH.test(path)) return `/api/service-write/orchestrator${path}`;
  return null;
}
