'use client';
// T-1071 (owner 19 Oct: "make sure no existing functionality is lost like this one"): folding Settings, Session and
// Batch jobs into System (T-985) dropped what those pages did beyond the overview: the full checks with why / fix /
// action links, Retry NSE fetch, "I read the checks", evening notes and screenshots, the controls and the alerts-per-day
// cap, the rules list with enforcement, data-source health and the source switch, holdings import, broker accounts, and
// the job details with incidents. Each comes back as a tab of System, using the same component as before. Places,
// modifies or cancels no order. T-1198: Accounts is system/AccountsView (the v1 Settings page is retired).
import Session from '@/components/session/Session';
import Settings from '@/components/settings/Settings';
import AccountsView from './AccountsView';
import BatchWorkspace from '@/components/BatchWorkspace';
import {SYSTEM_VIEWS, SystemTabs} from './system-tabs';
import styles from './SystemWorkspace.module.css';

export default function SystemView({view, config, kiteConfig}) {
  return <main className={styles.viewPage} data-system-view={view}>
    <header className={styles.header}>
      <div><h1>System</h1><p>{SYSTEM_VIEWS.find(([id]) => id === view)?.[2]}</p></div>
    </header>
    <SystemTabs view={view} />
    <div className={styles.viewBody}>
      {view === 'checks' ? <Session config={config} /> : null}
      {view === 'settings' ? <Settings config={kiteConfig || config} /> : null}
      {view === 'accounts' ? <AccountsView /> : null}   {/* T-1198: was the retired v1 Settings page */}
      {view === 'jobs' ? <BatchWorkspace /> : null}
    </div>
  </main>;
}
