'use client';
// The System tabs, each downloaded only when it is shown (server-rendered as before). Each tab makes one prepared read.
import dynamic from 'next/dynamic';
import Loading from '@/components/ui/Loading';

const tabLoading = () => <Loading label="Loading this tab" />;
const VIEWS = {
  health: dynamic(() => import('./HealthView'), {loading: tabLoading}),
  jobs: dynamic(() => import('./JobsView'), {loading: tabLoading}),
  storage: dynamic(() => import('./StorageView'), {loading: tabLoading}),
  kite: dynamic(() => import('./KiteView'), {loading: tabLoading}),
  settings: dynamic(() => import('./SettingsView'), {loading: tabLoading}),
  strategies: dynamic(() => import('./StrategiesView'), {loading: tabLoading}),
};
/** System › AI (/system?tab=ai), downloaded only for that tab. */
export const SystemAi = dynamic(() => import('@/components/ai/AiScreens').then(m => m.SystemAi), {loading: tabLoading});

export default function SystemView({view, config}) {
  const View = VIEWS[view] || VIEWS.health;
  return <View config={config} />;
}
