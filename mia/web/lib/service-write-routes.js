// T-1190: which proxied paths are backend writes, and where middleware.js sends them (edge-safe: no Node APIs).
// The browser's writes to decisions (/mia-backend/orchestrator, the desk's /api/orchestrator|operations|market|providers
// and /orchestrator-ui), trades (/mia-backend/tracker) and server (/mia-backend/server) are rewritten to the Node route
// /api/service-write/<backend>/<path>, which attaches the service token server-side. Reads keep next.config.js rewrites.
const SAFE_METHODS = new Set(['GET', 'HEAD', 'OPTIONS']);
const BACKEND_PROXY = /^\/mia-backend\/(server|orchestrator|tracker)(?:\/(.*))?$/;
const ORCHESTRATOR_API = /^\/api\/(?:orchestrator|operations|market|providers)(?:\/|$)/;
const ORCHESTRATOR_UI = /^\/orchestrator-ui(?:\/(.*))?$/;

export function serviceWritePath(method, pathname) {
  if (SAFE_METHODS.has(String(method || 'GET').toUpperCase())) return null;
  const path = String(pathname || '');
  let match = BACKEND_PROXY.exec(path);
  if (match) return `/api/service-write/${match[1]}/${match[2] || ''}`;
  if (ORCHESTRATOR_API.test(path)) return `/api/service-write/orchestrator${path}`;
  match = ORCHESTRATOR_UI.exec(path);
  if (match) return `/api/service-write/orchestrator/${match[1] || ''}`;
  return null;
}
