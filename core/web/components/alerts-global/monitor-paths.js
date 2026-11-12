// The web app's /monitor URLs live in this one module, the owner of GET /monitor in the web app (docs/architecture/
// owners.yaml monitor_poll); hooks/query-core DATASETS.monitor reads them from here.
// T-1655: no imports, so the shell's data layer does not pull the Desk's alert rules (alerts-fx.js) into every page.
// T-2592 (target architecture view 03): ONE /monitor read per tab: the compact view=alerts answer (the shell's alert
// rail, the Dashboard, Trades). T-3275: the Desk and the Charts list read their own prepared views since T-3266 / T-3272,
// so no page claims the old view=desk any more and its claim (claimDeskMonitor / hooks/query-core claimDeskView) is deleted.
export const MONITOR_PATH = '/api/ideas/monitor?mode=live&view=alerts';
// T-3114: a hidden tab's safety read: served the kept snapshot while one background build runs, and no viewer lease
export const HIDDEN_MONITOR_PATH = `${MONITOR_PATH}&hidden=1`;

/** The tab's one /monitor path now. */
export const monitorPath = (hidden = false) => (hidden ? HIDDEN_MONITOR_PATH : MONITOR_PATH);
