'use client';
// The three System pages (components/system/system-tabs.jsx), each downloaded only when it is shown (server-rendered as
// before). The AI is its own page (app/ai).
import dynamic from 'next/dynamic';
import Loading from '@/components/ui/Loading';

const tabLoading = () => <Loading label="Loading this page" />;
const VIEWS = {
  health: dynamic(() => import('./HealthView'), {loading: tabLoading}),
  kite: dynamic(() => import('./KiteView'), {loading: tabLoading}),
  setup: dynamic(() => import('./SetupView'), {loading: tabLoading}),
};

export default function SystemView({view, config}) {
  const View = VIEWS[view] || VIEWS.health;
  return <View config={config} />;
}
