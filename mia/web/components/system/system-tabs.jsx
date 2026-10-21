// T-1071: the System views (tabs). Plain module (no hooks): the server page reads viewOf, both views render SystemTabs.
import styles from './SystemWorkspace.module.css';

export const SYSTEM_VIEWS = Object.freeze([
  ['overview', 'Overview', 'Kite login, readiness, services, nightly jobs and every setting on one screen'],
  ['checks', 'Checks and notes', "Each check with why, the fix and its action; Retry NSE fetch; 'I read the checks'; notes and screenshots for the evening review; controls and the alerts-per-day cap"],
  ['settings', 'Kite, rules and data', 'Kite connection, account facts, the key rules with their enforcement and source, rules and strategies with their results and changes, data-source health, broker accounts'],
  ['accounts', 'Accounts and imports', 'Broker accounts (add, sync, remove), holdings import, mutual funds, system status'],
  ['jobs', 'Job details', 'Every nightly job with schedule, duration, error, latest result and run history; incidents and warnings'],
]);

export const viewOf = value => (SYSTEM_VIEWS.some(([id]) => id === value) ? value : 'overview');

export function SystemTabs({view}) {
  return <nav className={styles.tabs} aria-label="System views">
    {SYSTEM_VIEWS.map(([id, label, help]) => <a key={id} href={id === 'overview' ? '/system' : `/system?view=${id}`}
      aria-current={view === id ? 'page' : undefined} title={help}>{label}</a>)}
  </nav>;
}
