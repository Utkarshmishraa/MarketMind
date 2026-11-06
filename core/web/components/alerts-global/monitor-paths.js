// The web app's /monitor URLs live in this one module, the owner of GET /monitor in the web app (docs/architecture/
// owners.yaml monitor_poll); hooks/query-core DATASETS.monitor reads them from here.
// T-1655: no imports, so the shell's data layer does not pull the Desk's alert rules (alerts-fx.js) into every page.
// T-2592 (target architecture view 03): ONE /monitor read per tab. Every page reads the compact view=alerts answer (the
// shell's alert rail, the Dashboard, Trades); while the Desk or the Charts Desk list is drawn in a VISIBLE tab, that tab
// reads view=desk instead, which carries every field of view=alerts (core/ideas/tests/test_t2592_one_monitor_view.py),
// so the rail and the page take their own view of the same answer. A hidden tab (the sound owner keeps reading while
// the event stream is down) reads the compact view, as before.
export const MONITOR_PATH = '/api/ideas/monitor?mode=live&view=alerts';
// T-1510: the Desk's list read, so the Charts list is the Desk's list
export const DESK_MONITOR_PATH = '/api/ideas/monitor?mode=live&view=desk';
// T-3114: a hidden tab's safety read: served the kept snapshot while one background build runs, and no viewer lease
export const HIDDEN_MONITOR_PATH = `${MONITOR_PATH}&hidden=1`;

let deskClaims = 0;
const listeners = new Set();

/** The view this tab reads now: 'desk' while a Desk view is claimed, else 'alerts'. `hidden`: the rail's own read in
 *  a hidden tab (pages never poll while hidden) takes the compact view. */
export const monitorView = (hidden = false) => (deskClaims > 0 && !hidden ? 'desk' : 'alerts');
/** The tab's one /monitor path now. */
export const monitorPath = (hidden = false) => (hidden ? HIDDEN_MONITOR_PATH : monitorView() === 'desk' ? DESK_MONITOR_PATH : MONITOR_PATH);

/** The Desk (or the Charts Desk list) needs view=desk while it is drawn: returns the release (call it once). */
export function claimDeskMonitor() {
  deskClaims += 1;
  if (deskClaims === 1) listeners.forEach(fn => { try { fn(); } catch { /* a listener's own problem */ } });
  let done = false;
  return () => {
    if (done) return;
    done = true;
    deskClaims = Math.max(0, deskClaims - 1);
    if (!deskClaims) listeners.forEach(fn => { try { fn(); } catch { /* a listener's own problem */ } });
  };
}
/** fn() whenever the claimed view changes; returns the unsubscribe. */
export function onMonitorView(fn) { listeners.add(fn); return () => { listeners.delete(fn); }; }

/** The Desk's view of a /monitor answer: null for the compact alerts answer (the Desk waits for its own read). */
export const deskMonitorOf = data => (data && data.view !== 'alerts' ? data : null);
