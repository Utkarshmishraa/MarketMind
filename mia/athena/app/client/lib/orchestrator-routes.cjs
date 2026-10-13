// The Orchestrator dashboard (FastAPI on 127.0.0.1:8001) is served through this app's origin so remote private
// clients need only the Tailscale Serve app entry point. The dashboard's own files use absolute paths (/api/orchestrator/..., /workspace.js),
// so those exact paths are proxied too. Next applies these rewrites after its own pages and /api route handlers,
// and none of the prefixes below is used by a route handler in app/api (tests/orchestrator-routes.test.js checks).
// CommonJS: required by next.config.js.
const DASHBOARD_PAGE = '/orchestrator-ui';
const API_PREFIXES = ['/api/orchestrator', '/api/operations', '/api/market', '/api/providers'];
// Root-level files index.html loads (dashboard.css/js relative to the page, the rest absolute).
const ROOT_FILES = ['dashboard.css', 'dashboard.js', 'chart-library.js', 'trade-alarm.js', 'related-charts.js',
  'option-alerts.js', 'operations.js', 'release-ui.js', 'ideas-view.js', 'alerts-panel.js', 'workspace.js', 'replay-view.js', 'engine-strip.js', 'scanner-panel.js', 'context-panel.js', 'picks-panel.js', 'plan-panel.js', 'observed-panel.js','outcomes-panel.js', 'alert-acks.js', 'alerts-fx.js', 'alerts-fx.css', 'desk-poll.js', 'desk-format.js', 'desk-model.js', 'desk-v2.js', 'desk-v2.css', 'desk-review.js', 'desk-tour.js', 'desk-ai.js', 'desk-watch.js', 'desk-watch.css', 'desk-live-prices.js', 'coach.js', 'coach.css', 'coach-content.json'];

function orchestratorRewrites(base) {
  const target = String(base).replace(/\/$/, '');
  return [
    { source: DASHBOARD_PAGE, destination: `${target}/` },
    { source: `${DASHBOARD_PAGE}/:path*`, destination: `${target}/:path*` },
    ...API_PREFIXES.map(prefix => ({ source: `${prefix}/:path*`, destination: `${target}${prefix}/:path*` })),
    ...ROOT_FILES.map(file => ({ source: `/${file}`, destination: `${target}/${file}` })),
    { source: '/documentation/:id', destination: `${target}/documentation/:id` },
  ];
}

module.exports = { DASHBOARD_PAGE, API_PREFIXES, ROOT_FILES, orchestratorRewrites };
