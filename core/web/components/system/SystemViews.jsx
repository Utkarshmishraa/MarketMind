'use client';
// T-1071 / T-2507 (design 4): the System tabs other than Health and Services and jobs, each on the one-layout template
// (the shell header carries the tabs). T-1655: each tab's code is downloaded when that tab is shown (server-rendered as
// before), not with System's first page.
import dynamic from 'next/dynamic';
import Loading from '@/components/ui/Loading';

const tabLoading = () => <Loading label="Loading this tab" />;
const KiteAccountsView = dynamic(() => import('./KiteAccountsView'), {loading: tabLoading});
const StorageView = dynamic(() => import('./StorageView'), {loading: tabLoading});
/** System › AI (/system?tab=ai, T-1403), downloaded only for that tab. */
export const SystemAi = dynamic(() => import('@/components/ai/AiScreens').then(m => m.SystemAi), {loading: tabLoading});

export default function SystemView({view, config, kiteConfig}) {
  if (view === 'kite') return <KiteAccountsView config={kiteConfig || config} />;
  return <StorageView />;
}
