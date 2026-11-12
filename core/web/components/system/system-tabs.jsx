// The System tabs (the shell header shows them: components/shell/nav.js PAGE_TABS). Plain module: the server page reads
// viewOf / redirectFor. System › AI is ?tab=ai.
export const SYSTEM_VIEWS = Object.freeze([
  ['health', 'Health', 'What needs you now, every service, data age, Kite login and slow pages'],
  ['jobs', 'Jobs', 'Tonight’s chain, last runs, failures and their reason, the F&O ban list'],
  ['storage', 'Storage', 'What each store holds, backups, copies and disk left'],
  ['kite', 'Kite and accounts', 'Kite login, API use, broker accounts'],
  ['settings', 'Settings', 'Every setting and the owner’s live switches'],
  ['strategies', 'Strategies', 'The options lane’s scenarios, their decisions today, data health and research results'],
]);

/** Old view ids and their new tab (old bookmarks and links land on the new tab). */
export const OLD_VIEWS = Object.freeze({overview: 'health', services: 'health', accounts: 'kite', checks: 'health'});

export const viewOf = value => (SYSTEM_VIEWS.some(([id]) => id === value) ? value : 'health');

/** The URL an old view id moves to (its other query parameters kept; the hash is kept by the browser), or null. */
export function redirectFor(params = {}) {
  const to = OLD_VIEWS[params.view];
  if (!to) return null;
  const q = new URLSearchParams();
  for (const [k, v] of Object.entries(params)) if (v !== undefined && v !== null && !(k === 'view' && to === 'health')) q.set(k, k === 'view' ? to : String(v));
  const query = q.toString();
  return query ? `/system?${query}` : '/system';
}
