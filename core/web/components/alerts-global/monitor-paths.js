// The web app's /monitor URLs live in this one module, the owner of GET /monitor in the web app (docs/architecture/
// owners.yaml monitor_poll); hooks/query-core DATASETS reads them from here (monitorAlerts, monitorDashboard, monitorDesk).
// T-1655: no imports, so the shell's data layer does not pull the Desk's alert rules (alerts-fx.js) into every page.
export const MONITOR_PATH = '/api/orchestrator/monitor?mode=live&view=alerts';
// T-2128: the Dashboard's own monitor read, only the fields it reads (decisions read_views.dashboard_view; the default
// body was 600-714 KB live).
export const DASHBOARD_MONITOR_PATH = '/api/orchestrator/monitor?mode=live&view=dashboard';
// T-1510: the Desk's own list read (desk-v2.js polls the same URL), so the Charts list is the Desk's list
export const DESK_MONITOR_PATH = '/api/orchestrator/monitor?mode=live&view=desk';
