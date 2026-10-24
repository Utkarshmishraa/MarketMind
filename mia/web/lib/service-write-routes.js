// T-1190: which proxied paths are backend writes, and where middleware.js sends them (edge-safe: no Node APIs).
// The browser's writes to decisions (/mia-backend/orchestrator and the same-origin /api/orchestrator|operations|market|providers),
// trades (/mia-backend/tracker) and server (/mia-backend/server) are rewritten to the Node route
// /api/service-write/<backend>/<path>, which attaches the service token server-side. Reads keep next.config.js rewrites.
// T-1575: every prefix comes from the one route table (lib/front-door-routes.json).
import { DESK_API_PATH, proxyTarget } from './front-door.cjs';

const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);

export function serviceWritePath(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return null;
  const path = String(pathname || '');
  const proxied = proxyTarget(path);
  if (proxied) return `/api/service-write/${proxied[0]}/${proxied[1]}`;
  if (DESK_API_PATH.test(path)) return `/api/service-write/orchestrator${path}`;
  return null;
}
