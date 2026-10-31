// T-1071: the System views. Plain module (no hooks): the server page reads viewOf / redirectFor. T-1403 P5: the tabs
// themselves are in the shell header (components/shell/nav.js PAGE_TABS). T-2507 (design 4 and 8.2): five tabs, one job
// each: Health | Kite and accounts | Services and jobs | Storage and settings | AI (System › AI is ?tab=ai).
export const SYSTEM_VIEWS = Object.freeze([
  ['overview', 'Health', 'What needs you now, every before-you-trade check with its fix'],
  ['kite', 'Kite and accounts', 'Kite login, API key, permissions, Kite API use, broker accounts and the holdings import'],
  ['services', 'Services and jobs', 'Every service with restart, every job, the F&O ban list, data collection, slow pages, daily reliability'],
  ['storage', 'Storage and settings', 'What each data store holds, backups, disk left, and every setting with its enforcement'],
]);

/** T-2507: the retired view ids and their new home; the only alias kept (old bookmarks and links land on the new tab).
 *  Checks retired: its checks are Health items, its evening notes are Trades › History › Journal. */
export const OLD_VIEWS = Object.freeze({settings: 'kite', accounts: 'kite', jobs: 'services', checks: 'overview'});

export const viewOf = value => (SYSTEM_VIEWS.some(([id]) => id === value) ? value : 'overview');

/** The URL an old view id moves to (its other query parameters and the hash kept by the browser), or null. */
export function redirectFor(params = {}) {
  const to = OLD_VIEWS[params.view];
  if (!to) return null;
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && !(k === 'view' && to === 'overview')) q.set(k, k === 'view' ? to : String(v));
  const query = q.toString();
  return query ? `/system?${query}` : '/system';
}
