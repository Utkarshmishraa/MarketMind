'use client';
// T-1071 / T-2507 (design 4): the System tabs other than Health and Services and jobs, each on the one-layout template
// (the shell header carries the tabs). T-1655: each tab's code is downloaded when that tab is shown (server-rendered as
// before), not with System's first page.
import dynamic from 'next/dynamic';
import {PageLayout} from '@/components/ui';
import Loading from '@/components/ui/Loading';
import styles from './SystemScreens.module.css';

const tabLoading = () => <Loading label="Loading this tab" />;
const Session = dynamic(() => import('@/components/session/Session'), {loading: tabLoading});
const KiteAccountsView = dynamic(() => import('./KiteAccountsView'), {loading: tabLoading});
const StorageView = dynamic(() => import('./StorageView'), {loading: tabLoading});
/** System › AI (/system?tab=ai, T-1403), downloaded only for that tab. */
export const SystemAi = dynamic(() => import('@/components/ai/AiScreens').then(m => m.SystemAi), {loading: tabLoading});

export default function SystemView({view, config, kiteConfig}) {
  if (view === 'kite') return <KiteAccountsView config={kiteConfig || config} />;
  if (view === 'storage') return <StorageView />;
  // the evening-review notes form (System › Checks) until the Trades journal holds them; no tab links here
  return <main className={styles.screen} data-system-view="checks" data-page="system-checks">
    <h1 className="ui-sr">System · Checks</h1>
    <PageLayout label="System · Checks">
      <div className={styles.body} role="region" aria-label="System · Checks"><Session config={config} /></div>
    </PageLayout>
  </main>;
}
