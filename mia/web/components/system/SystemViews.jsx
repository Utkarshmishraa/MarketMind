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
// T-1655: each tab's code is downloaded when that tab is shown (server-rendered as before), not with System's first page.
import dynamic from 'next/dynamic';
import {PageLayout} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import {SYSTEM_VIEWS} from './system-tabs';
import styles from './SystemScreens.module.css';

const tabLoading = () => <Loading label="Loading this tab" />;
const Session = dynamic(() => import('@/components/session/Session'), {loading: tabLoading});
const Settings = dynamic(() => import('@/components/settings/Settings'), {loading: tabLoading});
const AccountsView = dynamic(() => import('./AccountsView'), {loading: tabLoading});
const JobsView = dynamic(() => import('./JobsView'), {loading: tabLoading});
const StorageView = dynamic(() => import('./StorageView'), {loading: tabLoading});
/** System › AI (/system?tab=ai, T-1403), downloaded only for that tab. */
export const SystemAi = dynamic(() => import('@/components/ai/AiScreens').then(m => m.SystemAi), {loading: tabLoading});

export default function SystemView({view, config, kiteConfig}) {
  if (view === 'storage') return <StorageView />;   // T-1516: its own KPI strip and table on the template
  if (view === 'jobs') return <JobsView />;   // T-2492: its own KPI strip and job cards on the template
  const label = SYSTEM_VIEWS.find(([id]) => id === view)?.[1] || 'System';
  return <main className={styles.screen} data-system-view={view} data-page={`system-${view}`}>
    <h1 className="ui-sr">System · {label}</h1>
    <PageLayout label={`System · ${label}`}>
      <div className={styles.body} role="region" aria-label={`System · ${label}`}>
        {view === 'checks' ? <Session config={config} /> : null}
        {view === 'settings' ? <>
          <Settings config={kiteConfig || config} />
          <p className={styles.links}><a href="/system?view=accounts">Broker accounts and imports →</a></p>
        </> : null}
        {view === 'accounts' ? <AccountsView /> : null}   {/* T-1198: was the retired v1 Settings page */}      </div>
    </PageLayout>
  </main>;
}
