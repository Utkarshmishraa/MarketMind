// T-1071: the System views. Plain module (no hooks): the server page reads viewOf. T-1403 P5: the tabs themselves are in
// the shell header (components/shell/nav.js PAGE_TABS); Accounts is reached from the Health and Kite tabs' own links.
export const SYSTEM_VIEWS = Object.freeze([
  ['overview', 'Health', 'What needs you now: Kite login, market data, services, incidents, tonight’s jobs, backups, AI'],   // T-2445
  ['services', 'Services', 'Every service card with restart, the nightly jobs, data collection, Kite API use and every setting'],
  ['checks', 'Checks', "Each check with why, the fix and its action; Retry NSE fetch; 'I read the checks'; notes and screenshots for the evening review; controls and the alerts-per-day cap"],
  ['settings', 'Kite', 'Kite connection, account facts, the key rules with their enforcement and source, rules and strategies with their results and changes, data-source health, broker accounts'],
  ['accounts', 'Accounts', 'Broker accounts (add, sync, remove), holdings import, mutual funds, system status'],
  ['jobs', 'Jobs', 'Every nightly job with schedule, duration, error, latest result and run history; incidents and warnings'],
  ['storage', 'Storage', 'What each data store holds, how many days it keeps, size, growth, retention, the copies and disk left'],   // T-1516
]);

export const viewOf = value => (SYSTEM_VIEWS.some(([id]) => id === value) ? value : 'overview');
