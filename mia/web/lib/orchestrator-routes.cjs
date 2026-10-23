// The framed Desk (the Orchestrator's own HTML at /orchestrator-ui) is served through this app's origin; its files use
// absolute paths (/api/orchestrator/..., /workspace.js), so those exact paths are proxied too. Next applies these rewrites
// after its own pages and /api route handlers, and none of the prefixes is used by a route handler in app/api
// (tests/t1575-front-door.test.js checks). T-1575: the paths are the desk_frame block of the one route table
// (front-door-routes.json); this whole file retires with the Desk merge (T-1574). CommonJS: required by next.config.js.
const {DESK_FRAME} = require('./front-door.cjs');

const DASHBOARD_PAGE = DESK_FRAME.page;
const API_PREFIXES = DESK_FRAME.api_prefixes;
// Root-level files index.html loads (dashboard.css/js relative to the page, the rest absolute). chart-library.js is a
// server route (vendor/lightweight-charts.js), ui-layout.js and /ui-core/* are mia/web/lib files the Orchestrator serves
// (T-1398); every other entry is a file in mia/orchestrator/dashboard/.
const ROOT_FILES = DESK_FRAME.root_files;
// T-1398: the shared layout core (mia/web/lib/ui-core, ONE copy) as the Desk loads it: /ui-core/<file>
const UI_CORE_PREFIX = DESK_FRAME.ui_core_prefix;

function orchestratorRewrites(base) {
  const target = String(base).replace(/\/$/, '');
  return [
    { source: DASHBOARD_PAGE, destination: `${target}/` },
    { source: `${DASHBOARD_PAGE}/:path*`, destination: `${target}/:path*` },
    ...API_PREFIXES.map(prefix => ({ source: `${prefix}/:path*`, destination: `${target}${prefix}/:path*` })),
    ...ROOT_FILES.map(file => ({ source: `/${file}`, destination: `${target}/${file}` })),
    { source: `${UI_CORE_PREFIX}/:file`, destination: `${target}${UI_CORE_PREFIX}/:file` },
  ];
}

module.exports = { DASHBOARD_PAGE, API_PREFIXES, ROOT_FILES, UI_CORE_PREFIX, orchestratorRewrites };
