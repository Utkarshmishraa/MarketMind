// T-1645: the old framed Desk (/orchestrator-ui, its root files and /ui-core) is deleted. What is left are the same-origin
// API prefixes (front-door-routes.json same_origin_api), still proxied to decisions for any read or write that names them
// without the /mia-backend/orchestrator prefix. Next applies these rewrites after its own pages and /api route handlers,
// and none of the prefixes is used by a route handler in app/api (tests/t1575-front-door.test.js checks). CommonJS:
// required by next.config.js.
const {SAME_ORIGIN_API} = require('./front-door.cjs');

const API_PREFIXES = SAME_ORIGIN_API.api_prefixes;

function orchestratorRewrites(base) {
  const target = String(base).replace(/\/$/, '');
  return API_PREFIXES.map(prefix => ({ source: `${prefix}/:path*`, destination: `${target}${prefix}/:path*` }));
}

module.exports = { API_PREFIXES, orchestratorRewrites };
