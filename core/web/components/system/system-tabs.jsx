// T-3409 (owner 12 Nov 2026: "consolidate the System pages", like Backtest): three System pages, not seven tabs, and AI on
// its own page (owner 21:05: "AI should be a separate page not inside system").
//   Health (/system)            can I trade and is everything running: readiness, services, data, the nightly jobs
//   Kite and accounts (?view=kite)  the Kite keys, both accounts' logins, API use, broker accounts
//   Setup (?view=setup)         the options lane's strategies, every setting and switch, the stores and backups
// The old tab addresses land on their new page and card (OLD_VIEWS: the card id after #); System › AI is /ai. Plain
// module: the server page reads viewOf / redirectFor; the shell header's tabs are components/shell/nav.js PAGE_TABS.
export const SYSTEM_VIEWS = Object.freeze([
  ['health', 'Health', 'Can you trade, every service, data age, slow pages and tonight’s jobs'],
  ['kite', 'Kite and accounts', 'Kite login for each account, the key and secret, API use, broker accounts'],
  ['setup', 'Settings', 'The options lane’s strategies and scenarios, every setting and switch'],
]);

/** Old view ids: their new page (null = Health) and the card they land on. */
export const OLD_VIEWS = Object.freeze({
  overview: {view: null}, services: {view: null}, checks: {view: null}, accounts: {view: 'kite'},
  jobs: {view: null, at: 'jobs-chain'},
  storage: {view: null, at: 'storage-act'},   // UI refinement ST5: the stores are Health's
  settings: {view: 'setup', at: 'settings'},
  strategies: {view: 'setup', at: 'strategy-now'},
});
/** System › AI moved to its own page. */
export const AI_PAGE = '/ai';

export const viewOf = value => (SYSTEM_VIEWS.some(([id]) => id === value) ? value : 'health');

/** The URL an old address moves to (its other query parameters kept), or null for a current address. */
export function redirectFor(params = {}) {
  if (params.tab === 'ai') return AI_PAGE;
  const old = OLD_VIEWS[params.view];
  if (!old) return null;
  const q = new URLSearchParams();
  if (old.view) q.set('view', old.view);
  for (const [k, v] of Object.entries(params)) if (k !== 'view' && v !== undefined && v !== null) q.set(k, String(v));
  const query = q.toString();
  return `/system${query ? `?${query}` : ''}${old.at ? `#${old.at}` : ''}`;
}
