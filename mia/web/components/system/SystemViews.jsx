'use client';
// T-1071 (owner 19 Oct: "make sure no existing functionality is lost like this one"): folding Settings, Session and
// Batch jobs into System (T-985) dropped what those pages did beyond the overview: the full checks with why / fix /
// action links, Retry NSE fetch, "I read the checks", evening notes and screenshots, the controls and the alerts-per-day
// cap, the rules list with enforcement, data-source health and the source switch, holdings import, broker accounts, and
// the job details with incidents. Each comes back as a tab of System, using the same component as before. Places,
// modifies or cancels no order. T-1198: Accounts is system/AccountsView (the v1 Settings page is retired).
// T-1403 P5: each tab is the one-layout template (the shell header carries the tabs, so the page's own title and tab row
// are gone); the tab's workspace is the content zone with one scroll owner. Accounts stays reachable from the Health
// page's Kite card and from the Kite tab (owner decision pending on the System tab list).
import {PageLayout} from '@/components/ui';
import Session from '@/components/session/Session';
import Settings from '@/components/settings/Settings';
import AccountsView from './AccountsView';
import BatchWorkspace from '@/components/BatchWorkspace';
import StorageView from './StorageView';
import {SYSTEM_VIEWS} from './system-tabs';
import styles from './SystemScreens.module.css';

export default function SystemView({view, config, kiteConfig}) {
  if (view === 'storage') return <StorageView />;   // T-1516: its own KPI strip and table on the template
  const label = SYSTEM_VIEWS.find(([id]) => id === view)?.[1] || 'System';
  return <main className={styles.screen} data-system-view={view} data-page={`system-${view}`}>
    <h1 className="ui-sr">System · {label}</h1>
    <PageLayout label={`System · ${label}`}>
      <div className={styles.body} role="region" aria-label={`System · ${label}`} tabIndex={0}>
        {view === 'checks' ? <Session config={config} /> : null}
        {view === 'settings' ? <>
          <Settings config={kiteConfig || config} />
          <p className={styles.links}><a href="/system?view=accounts">Broker accounts and imports →</a></p>
        </> : null}
        {view === 'accounts' ? <AccountsView /> : null}   {/* T-1198: was the retired v1 Settings page */}
        {view === 'jobs' ? <BatchWorkspace /> : null}
      </div>
    </PageLayout>
  </main>;
}
